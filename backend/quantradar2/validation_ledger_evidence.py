"""Read-only, bounded evidence projections for the experiment ledger."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import stat
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from .storage import TERMINAL, encode

IDENTITY = r"[0-9a-f]{32}"
SHA256 = r"[0-9a-f]{64}"
READ_LIMIT = 32 * 1024 * 1024
OUTPUTS = (
    "daily_records.csv", "daily_positions.csv", "trades.csv", "metrics.json", "selection_audit.json",
    "financial_queries.json", "data_health.json",
)
ARTIFACTS = OUTPUTS + (
    "request.json", "strategy.py", "effective_config.json", "environment.json",
    "prepared_archive.json", "data_preparation.json", "frozen_data.zip", "replay_validation.json",
)
PARSED_ARTIFACTS = {
    "daily_records.csv", "request.json", "prepared_archive.json", "replay_validation.json",
    "data_health.json", "effective_config.json", "environment.json", "data_preparation.json",
}
DATASET = "prepared/dataset.json"
DATASET_MANIFEST = "prepared/dataset-manifest.json"
DYNAMIC_MANIFEST = "prepared/dynamic-manifest.json"
PREPARED_MEMBER = re.compile(
    r"prepared/(?:dataset(?:-manifest)?\.json|dynamic-manifest\.json|task-identity\.json|"
    r"history\.json|corporate-actions\.json|financial\.npy|[0-9a-f]{64}|"
    r"market/[0-9]{6}\.(?:XSHG|XSHE|XBJE)\.npz)"
)
REQUEST_FIELDS = (
    "start_date", "end_date", "reference_date", "frequency", "execution_model", "initial_cash",
    "benchmark", "data_mode", "refresh_data",
)
MATCH_FIELDS = (*REQUEST_FIELDS[:7], "data_requirements", "extras")
DATA_STATES = {"pending", "blocked", "limited", "qualified", "unassessed", "ready"}


def valid(value, pattern=IDENTITY):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def digest(value):
    return hashlib.sha256(encode(value).encode("utf-8")).hexdigest()


def checksum(value):
    try:
        return digest(value)
    except (ValueError, TypeError, RecursionError):
        return None


def iso(value, *, timestamp=False):
    if not isinstance(value, str) or len(value) > 40:
        return None
    try:
        return (datetime if timestamp else date).fromisoformat(value).isoformat()
    except ValueError:
        return None


def obj(value):
    return value if isinstance(value, dict) else {}


def json_value(raw):
    try:
        return json.loads(raw) if raw is not None else None
    except (ValueError, RecursionError):
        return None


def raw_sha(raw):
    return hashlib.sha256(raw).hexdigest()


def is_redirect(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


class UnsafeEvidence(ValueError):
    pass


def file_stamp(info):
    return info.st_size, info.st_mtime_ns, info.st_ctime_ns


def local_stat(root, parts):
    """Inspect each component without following a symlink or a Windows junction."""
    path = root
    for index, part in enumerate(parts):
        path = path / part
        info = path.lstat()
        if is_redirect(info) or (index < len(parts) - 1 and not stat.S_ISDIR(info.st_mode)):
            raise UnsafeEvidence
    return path, info


def readonly(info):
    return stat.S_ISREG(info.st_mode) and not info.st_mode & (stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH)


def check_cache_link(root, cache_key, expected, info):
    if not valid(cache_key, SHA256) or not valid(expected, SHA256) or not readonly(info):
        raise UnsafeEvidence
    try:
        _, cached = local_stat(root, ("data-cache", cache_key, expected))
    except FileNotFoundError:
        raise UnsafeEvidence from None
    if not readonly(cached) or not os.path.samestat(info, cached):
        raise UnsafeEvidence


def file_evidence(root, parts, expected, size=None, *, parse=False, dataset_cache_key=None):
    result = {"sha256": expected, "bytes": size, "status": "missing", "observed_sha256": None}
    try:
        path, info = local_stat(root, parts)
        if not stat.S_ISREG(info.st_mode):
            raise UnsafeEvidence
        linked = info.st_nlink > 1
        if linked:
            if len(parts) != 4 or parts[0] != "runs" or parts[2:] != ("prepared", "dataset.json"):
                raise UnsafeEvidence
            check_cache_link(root, dataset_cache_key, expected, info)
        elif info.st_nlink != 1:
            raise UnsafeEvidence
        if parse and info.st_size > READ_LIMIT:
            return dict(result, status="too_large"), None
        with path.open("rb") as stream:
            before = os.fstat(stream.fileno())
            if (not os.path.samestat(info, before) or not stat.S_ISREG(before.st_mode)
                or before.st_nlink != info.st_nlink or (linked and not readonly(before))):
                raise UnsafeEvidence
            if parse:
                raw = stream.read(READ_LIMIT + 1)
                observed = raw_sha(raw)
            else:
                raw = None
                observed = hashlib.file_digest(stream, "sha256").hexdigest()
            after = os.fstat(stream.fileno())
        _, current = local_stat(root, parts)
        if linked:
            check_cache_link(root, dataset_cache_key, expected, current)
        # Windows can return change time from fstat and birth time from lstat.
        if (not os.path.samestat(before, current) or file_stamp(before) != file_stamp(after)
            or file_stamp(info) != file_stamp(current) or len({info.st_nlink, before.st_nlink, after.st_nlink, current.st_nlink}) != 1):
            return dict(result, status="unstable"), None
    except FileNotFoundError:
        return result, None
    except UnsafeEvidence:
        return dict(result, status="unsafe"), None
    except OSError:
        return dict(result, status="unreadable"), None
    result["observed_sha256"] = observed
    result["observed_bytes"] = before.st_size
    if observed != expected or (size is not None and size != before.st_size):
        return dict(result, status="mismatch"), None
    return dict(result, status="verified"), raw


def number(value):
    return type(value) in (float, int) and abs(value) <= 1e15


def config_view(raw):
    configuration = {}
    enums = {"frequency": ("day", "minute"), "execution_model": ("native", "daily_open_approximation"),
             "data_mode": ("auto", "live", "record", "prepared", "replay")}
    for key in REQUEST_FIELDS:
        value = raw.get(key)
        if key in enums and value in enums[key]:
            configuration[key] = value
        elif key.endswith("_date") and (value := iso(value)) is not None:
            configuration[key] = value
        elif key == "initial_cash" and number(value):
            configuration[key] = value
        elif key == "benchmark" and valid(value, r"[0-9]{6}\.(?:XSHG|XSHE|XBJE|SH|SZ|BJ)"):
            configuration[key] = value
        elif key == "refresh_data" and type(value) is bool:
            configuration[key] = value
    return configuration


def parameter_view(value):
    from .research import Research

    safe = {}
    for key in ("allocation", "bias_n", "momentum_n", "slope_n", "efficiency_n", "weights", "switch_ratio"):
        if key not in value:
            continue
        try:
            Research.validate_parameters({key: value[key]})
        except (ValueError, OverflowError):
            continue
        safe[key] = value[key]
    return safe


def data_view(value):
    source = obj(value)
    status = source.get("status")
    return {
        "status": status if isinstance(status, str) and status in DATA_STATES else "unassessed",
        "sha256": checksum(source) if source else None,
        "reason_count": len(source["reasons"]) if isinstance(source.get("reasons"), list) else 0,
    }


def metrics_from_daily(raw):
    """Use the same cumulative returns convention and 250-day year as research.metrics."""
    rows = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    first = previous = None
    nav = peak = 1.0
    drawdown = 0.0
    days = 0
    for row in rows:
        day = iso(row["date"][:10])
        if day is None or (previous is not None and day <= previous):
            raise ValueError
        nav = 1 + float(row["returns_pct"]) / 100
        if not math.isfinite(nav) or nav <= 0:
            raise ValueError
        first = first or day
        previous = day
        peak = max(peak, nav)
        drawdown = max(drawdown, 1 - nav / peak)
        days += 1
    if not days:
        raise ValueError
    annual = nav ** (250 / days) - 1
    if not math.isfinite(annual):
        raise ValueError
    return {"start": first, "end": previous, "trading_days": days, "total_return": nav - 1,
            "max_drawdown": drawdown, "annual_return": annual, "annualization_days": 250,
            "annual_return_extrapolated": days < 250}


@contextmanager
def read_metadata(store):
    with store.connection() as connection:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        yield connection


def metadata_run(db, run_id):
    row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
    if not row:
        return None
    return dict(row), [dict(a) for a in db.execute(
        "SELECT name, sha256, bytes FROM artifacts WHERE run_id=? ORDER BY name", (run_id,)
    )] if row["status"] in TERMINAL else []


def prepared_manifest(members, parsed):
    static = members.get(DATASET_MANIFEST)
    dynamic = members.get(DYNAMIC_MANIFEST)
    if bool(static) == bool(dynamic):
        return False
    if static:
        metadata = obj(parsed.get(DATASET_MANIFEST))
        sha = metadata.get("sha256")
        if not valid(sha, SHA256):
            return False
        if metadata.get("version") == 1:
            return members.get(DATASET) == sha
        return metadata.get("version") == 2 and members.get("prepared/" + sha) == sha
    metadata = obj(parsed.get(DYNAMIC_MANIFEST))
    files = obj(metadata.get("files"))
    required = {DATASET, "prepared/financial.npy", "prepared/history.json",
                "prepared/corporate-actions.json", "prepared/task-identity.json"}
    return (metadata.get("version") in (1, 2) and required <= members.keys() and bool(files)
            and all(members.get("prepared/" + name.replace("\\", "/")) == sha for name, sha in files.items()))


class EvidenceReader:
    def __init__(self, runtime, store):
        self.root = Path(runtime.root).resolve()
        self.store = store
        self._frozen = {}
        self._strategies = {}

    def strategy(self, revision_id):
        if revision_id not in self._strategies:
            with read_metadata(self.store) as db:
                row = db.execute("SELECT * FROM revisions WHERE id=?", (revision_id,)).fetchone()
            source = row["source"] if row and isinstance(row["source"], str) else None
            observed = raw_sha(source.encode("utf-8")) if source is not None else None
            expected = row["source_hash"] if row and valid(row["source_hash"], SHA256) else None
            # Manager.write_text translates every LF on Windows, including
            # the LF in an already-CRLF source received from an upload.
            windows_sha = raw_sha(source.replace("\n", "\r\n").encode("utf-8")) if source is not None else None
            self._strategies[revision_id] = ({
                "revision_id": revision_id if valid(revision_id) else None,
                "strategy_id": row["strategy_id"] if row and valid(row["strategy_id"]) else None,
                "revision": row["revision"] if row and type(row["revision"]) is int else None,
                "sha256": expected,
                "observed_sha256": observed,
                "status": "missing" if row is None else "verified" if expected and observed == expected else "mismatch",
            }, {observed, windows_sha} if source is not None else set())
        return self._strategies[revision_id]

    def request(self, packed):
        value = json_value(packed)
        if isinstance(value, dict):
            return value, "verified" if checksum(value) else "invalid"
        if isinstance(value, list) and len(value) == 2 and isinstance(value[0], dict) and valid(value[1], SHA256):
            request, schedule_sha = value
            state, raw = file_evidence(self.root, ("run-inputs", schedule_sha), schedule_sha, parse=True)
            schedule = json_value(raw)
            if state["status"] != "verified" or schedule is None:
                return request, "invalid" if state["status"] == "verified" else state["status"]
            request["extras"] = dict(obj(request.get("extras")), schedule=schedule)
            return request, "verified" if checksum(request) else "invalid"
        return {}, "invalid"

    def artifact(self, run_id, rows, name):
        row = rows.get(name)
        if row is None:
            return {"status": "unregistered", "sha256": None, "bytes": None, "observed_sha256": None}, None
        if not valid(row["sha256"], SHA256) or type(row["bytes"]) is not int or row["bytes"] < 0:
            return {"status": "invalid", "sha256": None, "bytes": None, "observed_sha256": None}, None
        return file_evidence(self.root, ("runs", run_id, name), row["sha256"], row["bytes"],
                             parse=name in PARSED_ARTIFACTS)

    def prepared_members(self, run_id, rows, members):
        checked, parsed = {}, {}
        for name in sorted({DATASET_MANIFEST, DYNAMIC_MANIFEST} & members.keys()):
            checked[name], content = file_evidence(self.root, ("runs", run_id, *name.split("/")),
                                                   members[name], parse=True)
            parsed[name] = json_value(content)
        manifest_matches = prepared_manifest(members, parsed)
        # Only the static v1 materialization links the registered cache object.
        # Its run manifest must match the archived manifest before the dataset is opened.
        cache_key = None
        version = obj(parsed.get(DATASET_MANIFEST)).get("version")
        if manifest_matches and type(version) is int and version == 1:
            _, data = self.artifact(run_id, rows, "data_preparation.json")
            preparation = obj(json_value(data))
            if preparation.get("network_fallback") is False:
                cache_key = preparation.get("dataset_key")
        for name in sorted(members.keys() - checked.keys()):
            checked[name], _ = file_evidence(self.root, ("runs", run_id, *name.split("/")), members[name],
                                             dataset_cache_key=cache_key if name == DATASET else None)
        return checked, manifest_matches

    def frozen(self, run_id, rows):
        if run_id in self._frozen:
            return self._frozen[run_id]
        result = {"source_run_id": run_id, "kind": None, "sha256": None,
                  "status": "unregistered", "members": {}, "observation_sha256": None}
        if "prepared_archive.json" in rows:
            state, raw = self.artifact(run_id, rows, "prepared_archive.json")
            result.update(kind="prepared_manifest", sha256=state["sha256"], status=state["status"],
                          observation_sha256=state["observed_sha256"])
            if raw is not None:
                members = json_value(raw)
                if (not isinstance(members, dict) or len(members) > 20000
                    or not ({DATASET_MANIFEST, DYNAMIC_MANIFEST} & members.keys())
                    or not all(valid(name, PREPARED_MEMBER) and valid(sha, SHA256) for name, sha in members.items())):
                    result["status"] = "invalid"
                else:
                    checked, manifest_matches = self.prepared_members(run_id, rows, members)
                    counts = {status: sum(item["status"] == status for item in checked.values())
                              for status in sorted({item["status"] for item in checked.values()})}
                    result.update(members=counts, observation_sha256=digest(checked),
                                  status="verified" if counts.keys() == {"verified"} else "member_failure")
                    if result["status"] == "verified" and not manifest_matches:
                        result["status"] = "invalid"
        elif "frozen_data.zip" in rows:
            state, _ = self.artifact(run_id, rows, "frozen_data.zip")
            result.update(kind="archive", sha256=state["sha256"], status=state["status"],
                          observation_sha256=state["observed_sha256"])
        self._frozen[run_id] = result
        return result

    def run(self, run_id, metadata, study_config=None, strategy_revision=None):
        if not valid(run_id) or metadata is None:
            return {"state": "missing", "issues": ["run_missing"], "run": None, "metrics": None}
        row, registry = metadata
        status = row["status"]
        rows = {a["name"]: a for a in registry if a["name"] in ARTIFACTS}
        request, request_status = self.request(row["request_json"])
        effective = json_value(row["effective_json"])
        if isinstance(effective, list) and len(effective) == 1 and isinstance(effective[0], dict):
            effective = dict(effective[0], request=request)
        environment = json_value(row["environment_json"])
        revision, strategy_file_shas = self.strategy(row["revision_id"])
        issues = []
        if request_status != "verified":
            issues.append("request_unavailable")
        if revision["status"] != "verified":
            issues.append("revision_unavailable")
        differences = []
        notices = []
        if study_config is not None and request_status == "verified":
            differences = [name for name in MATCH_FIELDS if request.get(name) != study_config.get(name)]
            if ("data_requirements" in differences and study_config.get("data_requirements") is None
                and obj(study_config.get("data_check")).get("status") in ("pending", "blocked")
                and request.get("data_requirements_origin") in ("automatic", "historical-index-and-financial-query", "declared")
                and obj(request.get("data_requirements"))):
                differences.remove("data_requirements")
                notices.append("study_data_plan_completed")
            if strategy_revision != row["revision_id"]:
                differences.append("revision_id")
            if differences:
                issues.append("study_config_differs")
        run = {
            "id": run_id, "status": status,
            **{name: iso(row[name], timestamp=True) for name in ("created_at", "started_at", "finished_at")},
            "error_sha256": checksum(row["error"]) if row["error"] else None,
            "request_status": request_status, "request_sha256": checksum(request) if request_status == "verified" else None,
            "stored_request_sha256": checksum(json_value(row["request_json"])), "configuration": config_view(request),
            "parameters": parameter_view(obj(request.get("extras"))),
            "configuration_differences": differences, "strategy": revision,
            "effective_sha256": checksum(effective) if isinstance(effective, dict) else None,
            "engine_sha256": checksum(environment) if isinstance(environment, dict) else None,
            "data_check": data_view(request.get("data_check")), "artifacts": {}, "frozen_input": None,
        }
        raw_files = {}
        for name in rows:
            if name not in {"prepared_archive.json", "frozen_data.zip", "data_preparation.json"}:
                run["artifacts"][name], raw_files[name] = self.artifact(run_id, rows, name)
                if run["artifacts"][name]["status"] != "verified":
                    issues.append("registered_artifact_unavailable")
        if raw_files.get("data_health.json") is not None:
            run["data_check"] = data_view(json_value(raw_files["data_health.json"]))
        observation = {"run": run}
        if notices:
            observation["notices"] = notices
        if status != "SUCCEEDED":
            state = {"QUEUED": "pending", "RUNNING": "pending", "FAILED": "failed",
                     "CANCELLED": "cancelled", "INTERRUPTED": "interrupted"}.get(status, "missing")
            if status == "FAILED" and isinstance(row["error"], str) and row["error"].startswith(
                ("DomainValidationError: Data check blocked:", "DomainValidationError: Data check pending:")
            ):
                state = "rejected"
                issues.append("data_gate_blocked")
            return dict(observation, state=state, issues=sorted(set(issues)), metrics=None)

        if run["data_check"]["status"] in {"blocked", "pending"}:
            issues.append("data_gate_blocked")
        runtime_request = json_value(raw_files.get("request.json"))
        if not isinstance(runtime_request, dict) or not run["request_sha256"] or checksum(runtime_request) != run["request_sha256"]:
            issues.append("runtime_request_unverified")
        if not run["effective_sha256"] or checksum(json_value(raw_files.get("effective_config.json"))) != run["effective_sha256"]:
            issues.append("runtime_config_unverified")
        if not run["engine_sha256"] or checksum(json_value(raw_files.get("environment.json"))) != run["engine_sha256"]:
            issues.append("runtime_environment_unverified")
        observed_strategy = run["artifacts"].get("strategy.py", {})
        if observed_strategy.get("status") != "verified" or observed_strategy.get("sha256") not in strategy_file_shas:
            issues.append("runtime_strategy_unverified")
        frozen = self.frozen(run_id, rows) if request.get("data_mode") in ("prepared", "record") else None
        if request.get("data_mode") == "replay":
            original_id = request.get("frozen_source_run_id")
            replay = obj(json_value(raw_files.get("replay_validation.json")))
            if valid(original_id) and original_id != run_id and replay.get("source_run") == original_id and replay.get("network_fallback") is False:
                with read_metadata(self.store) as db:
                    original = metadata_run(db, original_id)
                if original and original[0]["status"] == "SUCCEEDED":
                    original_request, original_state = self.request(original[0]["request_json"])
                    ignored = {"data_mode", "data_check", "frozen_source_run_id"}
                    if (original_state == "verified" and original[0]["revision_id"] == row["revision_id"]
                        and {k: v for k, v in original_request.items() if k not in ignored}
                        == {k: v for k, v in request.items() if k not in ignored}):
                        frozen = self.frozen(original_id, {item["name"]: item for item in original[1]})
        run["frozen_input"] = frozen
        if not frozen or frozen["status"] != "verified":
            issues.append("frozen_input_unverified")
        try:
            daily = raw_files.get("daily_records.csv")
            metrics = metrics_from_daily(daily) if daily is not None else None
        except (csv.Error, UnicodeError, ValueError, OverflowError, KeyError, TypeError):
            metrics = None
        if metrics is None:
            issues.append("daily_result_unverified")
        return dict(observation, state="insufficient" if issues else "verified", issues=sorted(set(issues)), metrics=metrics)
