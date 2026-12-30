"""Authenticated local exports. No user-supplied paths or live market reads."""

import csv
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
from threading import Lock

from ..runtime import ROOT
from . import Conflict
from .workpaper import FIELD_LABELS, FIELDS, STATUS

_EXCEL_LOCK = Lock()
_LOG = logging.getLogger(__name__)


def csv_cell(value):
    if isinstance(value, str) and (value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(("=", "+", "-", "@"))):
        return "'" + value
    return value


def csv_bytes(paper):
    """One row per raw index member. Base list first, then exclusions."""
    buf = io.StringIO(newline="")
    out = csv.writer(buf)
    out.writerow(["计算日", "代码", "名称", "板块", "ST 标记", "停牌或无成交", "收盘价（元）", "成交量（股）",
                  "基础池", "状态", "原因", *FIELD_LABELS.values(), "采用 PB", "经营现金流入比",
                  "PB 条件", "扣非利润条件", "流入条件", "流入比条件", "ROE 条件", "同比条件",
                  "得分", "排名", "模拟股数", "温度", "完整核验", "运行编号", "底稿摘要"])
    for row in sorted(paper["rows"], key=lambda r: (not r["base"], r["symbol"])):
        facts, checks = row["facts"] or {}, row["checks"] or {}
        flags = {True: "是", False: "否", None: "未判断"}
        values = [paper["trade_date"], row["symbol"], row["name"], row["board"],
                  "未判断" if row["st"] is None else row["st"] or "正常",
                  flags[row["paused"]], row["close"], row["volume"], flags[row["base"]],
                  STATUS[row["status"]], "、".join(row["reasons"]), *(facts.get(k) for k in FIELDS),
                  row["pb_used"], row["cash_ratio"],
                  *(flags[checks.get(k)] for k in ("pb", "profit", "inflow", "cash", "roe", "growth")),
                  row["score"], row["rank"], row["held_shares"],
                  {"cold": "冷", "warm": "温", "hot": "热"}[paper["index"]["regime"]],
                  flags[paper["complete_for_delivery"]], paper["run_id"], paper["digest"]]
        out.writerow([csv_cell(v) for v in values])
    return buf.getvalue().encode("utf-8-sig")


def workbook_bytes(runtime, paper):
    """Cache one workbook per verified payload and builder. Isolate Node from the API."""
    pinned = runtime.root / "excel-runtime"
    bundled = Path.home() / ".cache/codex-runtimes/codex-primary-runtime/dependencies/node"
    node_root = Path(os.environ.get("QUANTRADAR2_EXCEL_RUNTIME", pinned if pinned.is_dir() else bundled))
    node = node_root / "bin" / ("node.exe" if os.name == "nt" else "node")
    modules = node_root / "node_modules"
    builder = ROOT / "scripts/ops/white_horse_workpaper.mjs"
    directory = runtime.root / "workpaper-exports"
    try:
        key = sha256(builder.read_bytes() + paper["digest"].encode("ascii")).hexdigest()
        with _EXCEL_LOCK:
            directory.mkdir(parents=True, exist_ok=True)
            cached = directory / (key + ".xlsx")
            checksum = directory / (key + ".sha256")
            if cached.is_file() and checksum.is_file():
                raw = cached.read_bytes()
                if sha256(raw).hexdigest() == checksum.read_text(encoding="ascii"):
                    return raw
            if not node.is_file() or not (modules / "@oai/artifact-tool").is_dir():
                raise Conflict("本机缺少 Excel 导出组件，请先下载 CSV 或 JSON")
            with tempfile.TemporaryDirectory(dir=directory) as staging:
                temp = Path(staging)
                script = temp / builder.name
                shutil.copyfile(builder, script)
                options = dict(cwd=temp, capture_output=True, check=True,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                link = temp / "node_modules"
                out = temp / "paper.xlsx"
                try:
                    if os.name == "nt":
                        subprocess.run([node, "-e", "require('fs').symlinkSync(process.argv[1],'node_modules','junction')",
                                        modules.resolve()], timeout=15, **options)
                    else:
                        link.symlink_to(modules.resolve(), target_is_directory=True)
                    subprocess.run([node, script, out], input=json.dumps(paper, ensure_ascii=False,
                                   allow_nan=False).encode(), timeout=150, **options)
                finally:
                    # Detach only the link in this private staging folder.
                    # No recursive cleanup should ever see the module tree.
                    if os.name == "nt" and link.is_junction():
                        link.rmdir()
                    elif link.is_symlink():
                        link.unlink()
                raw = out.read_bytes()
                if not raw.startswith(b"PK"):
                    raise Conflict("底稿导出格式有误，请下载 CSV 或 JSON")
                out.replace(cached)
                checksum.write_text(sha256(raw).hexdigest(), encoding="ascii")
                return raw
    except (OSError, subprocess.SubprocessError) as exc:
        _LOG.warning("White Horse XLSX export failed (%s, exit %s)", type(exc).__name__,
                     getattr(exc, "returncode", "n/a"))
        raise Conflict("Excel 导出未完成，请下载 CSV 或 JSON") from None
