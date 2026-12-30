"""Project catalogue, feasibility checks and the fixed weekly reproduction protocol."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import psutil

from .core.errors import DomainValidationError, NotFoundError
from .data_health import qmt_roots
from .qmt_files import executable, read_file
from .report_reproduction import registry
from .runtime import ROOT
from .storage import Store, now

WEEKLY = "maisie-etf-rotation"
MARKET = "full-market-etf"
PROTOCOL = json.loads(Path(__file__).with_name("weekly_protocol.json").read_text("utf-8"))
UPSTREAM = "https://github.com/Maisie1019/Strategy_A-Share-ETF-Rotation-Strategy"
GAPS = [
    ("历史 ETF 名单", "需要含退市基金的逐日证券主表，才能重建每次调仓的候选池。"),
    ("基金份额及跟踪指数", "缺少日份额和带生效区间的跟踪指数适配。"),
    ("公告时点持仓", "缺少按公告日期读取基金持仓的查询接口。"),
    ("分钟行情与回放", "13:05 风控和逐分钟止损需要动态池分钟预准备，原版执行器尚未支持。"),
]
ARTIFACTS = {*PROTOCOL["reference_hashes"], "coverage.csv", "corporate-actions.json", "verification.json"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def daily_files():
    for symbol in PROTOCOL["symbols"]:
        code, exchange = symbol.split(".")
        yield Path(exchange, "86400", code + ".DAT")


def weekly_repo(runtime=None):
    if runtime is not None:
        restored = runtime.root / "project-sources" / WEEKLY
        if restored.is_dir():
            return restored
    return Path(os.environ.get("QUANTRADAR2_MAISIE_SOURCE", ROOT / "var/third-party/maisie-etf-rotation"))


def snapshot_dir(runtime):
    return runtime.root / "project-inputs" / WEEKLY / PROTOCOL["as_of"]


def checks(runtime, project):
    if project == MARKET:
        from .run_config import data_mode
        from .fundamental_query import FIELDS
        source = (ROOT / "examples/v2/full_market_etf_rotation_joinquant.py").read_text("utf-8-sig")
        result = [dict(label=label, ok=False, detail=reason) for label, reason in GAPS]
        for index, frequency in [(0, "day"), (3, "minute")]:
            try:
                data_mode(source, "prepared", frequency, benchmark="510300.XSHG")
            except DomainValidationError as exc:
                result[index]["detail"] += " " + str(exc)
            else:
                result[index]["detail"] += " 执行入口检查通过，仍需原版覆盖认证。"
        for index, needed in [(1, {"FUND_SHARE_DAILY", "FUND_INVEST_TARGET"}), (2, {"FUND_PORTFOLIO_STOCK"})]:
            missing = sorted(needed.difference(FIELDS))
            if missing:
                result[index]["detail"] += " 未接入表：" + "、".join(missing)
        return result
    if project != WEEKLY:
        return []
    repo = weekly_repo(runtime)
    revision = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip() if repo.is_dir() else ""
    snapshot = snapshot_dir(runtime)
    frozen = snapshot.is_dir()
    directory = snapshot if frozen else qmt_roots()[0]
    missing = [p.stem for p in daily_files() if not (directory / p).is_file()]
    events = (snapshot / "corporate-actions.json").is_file() if frozen else (directory / "DividData/CURRENT").is_file()
    try:
        reader = executable().is_file()
    except ValueError:
        reader = False
    return [
        dict(label="策略修订", ok=revision == PROTOCOL["revision"], detail=f"{repo} · 要求 {PROTOCOL['revision']}"),
        dict(label="ETF 日线", ok=not missing, detail=("缺少 " + "、".join(missing)) if missing else
             f"{len(PROTOCOL['symbols'])} 份日线文件 · {'已冻结，运行时复验哈希' if frozen else '首次运行冻结后核查区间'}"),
        dict(label="公司行为", ok=events, detail="分红与份额折算 · " + str(directory)),
        dict(label="本地行情解析器", ok=reader, detail="qmt-reader · 只读日线"),
    ]


def freeze(runtime):
    destination = snapshot_dir(runtime)
    files = [*daily_files(), Path("corporate-actions.json")]
    if not destination.exists():
        from .source_drift import read_actions
        from .dynamic_prepared import dump
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
            stage = Path(temp) / "snapshot"
            stage.mkdir()
            source = qmt_roots()[0]
            hashes = {}
            for path in daily_files():
                target = stage / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((source / path).read_bytes())
                dates = [r["date"] for r in read_file(target) if r["date"] <= PROTOCOL["as_of"]
                         and min(r["open"], r["close"], r["volume"]) > 0]
                expected = PROTOCOL["coverage"][path.stem]
                if not dates or [dates[0], dates[-1], len(dates)] != expected:
                    raise ValueError(f"{path.stem} 日线与基准覆盖不符，要求 {expected}")
                hashes[path] = digest(target)
            dump(stage / "corporate-actions.json", read_actions(source, PROTOCOL["symbols"]))
            if any(digest(source / path) != value for path, value in hashes.items()):
                raise ValueError("冻结期间行情发生变化，请重试")
            manifest = {p.as_posix(): digest(stage / p) for p in files}
            (stage / "manifest.json").write_text(json.dumps(manifest, sort_keys=True), encoding="utf-8")
            stage.rename(destination)
    manifest = json.loads((destination / "manifest.json").read_text("utf-8"))
    if manifest != {p.as_posix(): digest(destination / p) for p in files}:
        raise ValueError("冻结输入校验失败")
    return destination


class Projects:
    def __init__(self, store, runtime, research):
        self.store, self.runtime, self.research = store, runtime, research
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS reproduction_projects (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, source TEXT NOT NULL, question TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS reproduction_runs (
                    id TEXT PRIMARY KEY, project TEXT NOT NULL, created TEXT NOT NULL,
                    status TEXT NOT NULL, pid INTEGER, birth REAL, error TEXT);
                CREATE TABLE IF NOT EXISTS reproduction_study_links (
                    project TEXT NOT NULL, study TEXT NOT NULL REFERENCES research_studies(id),
                    PRIMARY KEY(project, study));
                CREATE UNIQUE INDEX IF NOT EXISTS reproduction_active ON reproduction_runs(project)
                    WHERE status='running';
            """)

    def create(self, title, source, question):
        fields = [x.strip() for x in (title, source, question)]
        if not all(fields):
            raise DomainValidationError("请填写项目名称、原文来源和复现目标")
        identity = "local-" + uuid.uuid4().hex
        with self.store.connection() as db:
            db.execute("INSERT INTO reproduction_projects VALUES (?,?,?,?)", (identity, *fields))
        return {"id": identity}

    def catalog(self):
        items = {p["id"]: dict(id=p["id"], title=p["title"], source=p.get("institution") or "研究报告",
                  question=p.get("scope") or "", kind="report", target="reproduction", status="已登记")
                 for p in registry(ROOT, self.runtime.root)}
        items[WEEKLY].update(kind="weekly", status="可核对", source=UPSTREAM)
        items[MARKET] = dict(id=MARKET, title="全市场 ETF 轮动买卖调优版", source="聚宽 · 82617",
                            question="按历史全市场基金池和盘中信号复现原版策略", kind="blocked", status="等待数据")
        for target, title in [("etf-volume", "ETF 成交量研究"), ("strategy-evaluation", "小三阳策略评估")]:
            items[target] = dict(id=target, title=title, source="本地专题", question="", kind="topic",
                                 target=target, status="专题研究")
        for study in self.research.studies():
            items[study["id"]] = dict(id=study["id"], title=study["title"], source="研究工作区",
                                      question=study["question"], kind="study", target="research", status="实验记录")
        with self.store.connection() as db:
            for row in db.execute("SELECT * FROM reproduction_projects ORDER BY rowid DESC"):
                items[row["id"]] = dict(row) | dict(kind="draft", status="待定义方案")
        return sorted(items.values(), key=lambda p: {WEEKLY: 0, MARKET: 1}.get(p["id"], 2))

    def runs(self, project=None):
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute("SELECT * FROM reproduction_runs WHERE status='running'").fetchall()
            for row in rows:
                try:
                    live = psutil.Process(row["pid"]).create_time() == row["birth"]
                except psutil.NoSuchProcess:
                    live = False
                except psutil.AccessDenied:
                    # Keep the active reservation until liveness can be verified.
                    continue
                if not live:
                    db.execute("UPDATE reproduction_runs SET status='failed', error='计算进程已退出' WHERE id=?", (row["id"],))
            return [dict(r) for r in db.execute(
                "SELECT id,project,created,status,error FROM reproduction_runs WHERE (? IS NULL OR project=?) ORDER BY created DESC",
                (project, project))]

    def submit(self, project):
        if project not in (WEEKLY, MARKET):
            raise NotFoundError(project)
        gaps = [c for c in checks(self.runtime, project) if not c["ok"]]
        if gaps:
            raise DomainValidationError("；".join(c["label"] + "：" + c["detail"] for c in gaps))
        self.runs(project)
        with self.store.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            active = db.execute("SELECT id FROM reproduction_runs WHERE project=? AND status='running'", (project,)).fetchone()
            if active:
                return dict(id=active["id"])
            identity = uuid.uuid4().hex
            folder = self.runtime.root / "project-runs" / identity
            folder.mkdir(parents=True)
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("QMT_", "BIG_QMT_", "JQDATA_"))}
            env.update(PYTHONPATH=str(ROOT / "backend"), PYTHONUTF8="1",
                       QUANTRADAR2_RUNTIME=str(self.runtime.root))
            with (folder / "execution.log").open("w", encoding="utf-8") as log:
                proc = subprocess.Popen([sys.executable, "-m", "quantradar2.projects", identity],
                                        cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                birth = psutil.Process(proc.pid).create_time()
            except psutil.NoSuchProcess:
                db.execute("INSERT INTO reproduction_runs VALUES (?,?,?,'failed',?,NULL,?)",
                           (identity, project, now(), proc.pid, "计算进程在启动期间退出"))
            else:
                db.execute("INSERT INTO reproduction_runs VALUES (?,?,?,'running',?,?,NULL)",
                           (identity, project, now(), proc.pid, birth))
        return dict(id=identity)


def execute(identity):
    from .runtime import Runtime
    runtime = Runtime.from_env()
    store = Store(runtime.root / "metadata.sqlite3")
    with store.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        owner = db.execute("SELECT pid,birth FROM reproduction_runs WHERE id=? AND status='running'",
                           (identity,)).fetchone()
        process = psutil.Process()
        # A Windows venv launcher starts the actual interpreter as a child.
        if not owner or not any(p.pid == owner["pid"] and p.create_time() == owner["birth"]
                                for p in [process, *process.parents()]):
            return
        db.execute("UPDATE reproduction_runs SET pid=?, birth=? WHERE id=?",
                   (process.pid, process.create_time(), identity))
    out = runtime.root / "project-runs" / identity
    try:
        import pandas as pd
        sys.path.insert(0, str(ROOT / "scripts"))
        import v2_logbias_rotation as weekly
        snapshot = freeze(runtime)
        weekly.run(weekly_repo(runtime), out, pd.Timestamp(PROTOCOL["as_of"]), pd.Timestamp(PROTOCOL["next_session"]), snapshot)
        hashes = {name: digest(out / name) for name in PROTOCOL["reference_hashes"]}
        metrics = list(csv.DictReader((out / "metrics.csv").read_text("utf-8").splitlines()))
        comparison = {r["model"]: {k: float(r[k]) for k in ("total_return", "annual_return", "max_drawdown")}
                      for r in metrics if r["period"] == "reference" and r["model"] in ("published_after", "audit_qmt")}
        verification = dict(source_revision=weekly.COMMIT, script_sha256=digest(Path(weekly.__file__)),
                            snapshot_sha256=digest(snapshot / "manifest.json"), hashes=hashes, comparison=comparison,
                            differences=[k for k,v in hashes.items() if v != PROTOCOL["reference_hashes"][k]])
        (out / "verification.json").write_text(json.dumps(verification, indent=2), "utf-8")
        status, error = "completed", None
    except Exception as exc:
        import traceback
        traceback.print_exc()
        status, error = "failed", str(exc)[:1800]
    with store.connection() as db:
        db.execute("UPDATE reproduction_runs SET status=?,error=? WHERE id=?", (status, error, identity))


if __name__ == "__main__":
    execute(uuid.UUID(sys.argv[1]).hex)
