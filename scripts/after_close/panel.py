"""Small, same-origin panel. Only an explicit same-day POST can launch one run."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from html import escape
from pathlib import Path
from threading import Lock

from . import binding, paper

STATUS = {
    "accepted": "飞书已接收",
    "rejected": "飞书拒绝了消息，请在主机核对机器人配置",
    "unknown": "回执不明确，请先在群里核实",
    "unreachable": "未连上飞书，请在主机检查网络",
    "sending": "投递中或连接已中断，请勿重发",
}
KIND = {"warning": "数据预警", "hold": "持仓状态", "plan": "条件预案"}
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'",
}


def receipt(folder, day):
    path = folder / "paper.sqlite"
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "notifications" not in tables:
            return None
        row = db.execute(
            "SELECT status,kind,updated,digest FROM notifications WHERE day=?", (day,)
        ).fetchone()
        if not row:
            return None
        status, kind, updated, digest = row
        content = ""
        if "reports" in tables and status == "accepted":
            report = db.execute(
                "SELECT body FROM reports WHERE day=? AND digest=?", (day, digest)
            ).fetchone()
            if report and sha256(report[0].encode()).hexdigest() == digest:
                content = "\n".join(report[0].splitlines()[2 if kind == "warning" else 1 :])
        return status, kind, datetime.fromisoformat(updated).strftime("%H:%M:%S"), content


class Panel:
    def __init__(self, root, *, folder=None):
        self.root = root
        self.folder = folder
        self.worker = None
        self.worker_day = None
        self.lock = Lock()
        self.checked = None

    def _launch(self, *, verify):
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            exe = exe.with_name("python.exe")
        # The viewer never loads a Webhook, accepts parameters or handles worker stdout.
        return subprocess.Popen(
            [
                str(exe),
                "-E",
                "-s",
                "-B",
                "-X",
                "utf8",
                "-m",
                "scripts.after_close",
                "--check-binding" if verify else "--send",
            ],
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )

    def _ready(self, folder):
        path = folder / binding.FILENAME
        if not path.is_file():
            return False
        stamp = path.stat().st_mtime_ns
        if stamp != self.checked:
            probe = self._launch(verify=True)
            if probe.wait(timeout=20) != 0:
                return False
            self.checked = stamp
        return True

    def _current(self, now):
        day = now.date().isoformat()
        if self.worker is not None and self.worker.poll() is None:
            return "正在核对行情和模拟仓", "完整回放需要几分钟。稍后刷新本页即可查看回执。", False
        if self.folder is None and not os.environ.get("LOCALAPPDATA"):
            return "仅供预览", "请在已绑定群机器人的 Windows 主机上使用。", False
        folder = self.folder or binding.directory()
        sent = receipt(folder, day)
        ready = self._ready(folder)
        if sent:
            status, kind, stamp, text = sent
            label = f"{KIND[kind]} · {STATUS[status]} · {stamp}"
            if not ready:
                text += "\n当前进程无法读取绑定，请在主机检查 Windows 用户。"
            return label, text or "该交易日已有投递记录，系统已阻止重复发送。", False
        if not ready:
            return "机器人配置不可用", "请在主机检查 Windows 用户和群机器人绑定。", False
        if not paper.is_session(now.date()):
            return "今日休市", "本次不运行或推送。", False
        if not paper.eligible(now):
            return "等待收盘", "北京时间 15:00 后可运行当日核验。", False
        if self.worker is not None and self.worker_day == day and self.worker.returncode:
            return "上次运行未取得回执", "请在主机核对本地状态后再试。", False
        return "今日尚未推送", "运行后向群里发送一条模拟仓状态。数据缺失时只发预警。", True

    def show(self, *, submit=None, now=None):
        with self.lock:
            now = (now or datetime.now(paper.CHINA)).astimezone(paper.CHINA)
            day = now.date().isoformat()
            try:
                title, body, enabled = self._current(now)
                if submit is not None:
                    if submit != f"day={day}".encode("ascii") or not enabled:
                        return None
                    self.worker = self._launch(verify=False)
                    self.worker_day = day
                    return "started"
            except (OSError, ValueError, KeyError, sqlite3.Error, subprocess.SubprocessError):
                if submit is not None:
                    return None
                title, body, enabled = "暂时无法核验", "请在主机检查当日运行状态。", False
        action = (
            '<form method="post" action="/after-close/run">'
            f'<input type="hidden" name="day" value="{day}">'
            '<button type="submit">运行并推送到群</button></form>'
            if enabled
            else ""
        )
        panel = (
            '<section class="live" aria-label="盘后投递状态">'
            f'<div class="stamp">{day} · 北京时间 &nbsp; / &nbsp; 飞书群「{paper.GROUP}」</div>'
            f'<h2>{escape(title)}</h2><p>{escape(body)}</p><div class="actions">{action}'
            '<a href="/after-close">刷新状态</a></div></section>'
        )
        page = (self.root / "scripts/after_close/preview.html").read_text(encoding="utf-8")
        return page.replace("<!--paper-status-->", panel)
