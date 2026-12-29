"""Run or inspect one after-close paper report. No background services."""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import binding, delivery, paper, state

LABELS = {
    "accepted": "飞书已接收",
    "rejected": "飞书明确拒绝",
    "unreachable": "未建立飞书连接",
    "unknown": "送达情况未知，勿重复发送",
    "sending": "投递中或已中断，勿重复发送",
    "duplicate": "已拦截重复发送",
}


def main():
    cli = argparse.ArgumentParser(description="白马冷热切换 · 当日模拟仓盘后核验，默认只在本机预览")
    cli.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[4])
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--send", action="store_true", help=f"发送到「{paper.GROUP}」")
    action.add_argument("--status", action="store_true", help="仅查询本机当日回执")
    action.add_argument("--check-binding", action="store_true", help="仅检查当前用户能否读取加密配置")
    action.add_argument(
        "--retry-rejected", action="store_true", help="仅在修正明确拒绝或未建连的原因后手动重试"
    )
    run = cli.add_mutually_exclusive_group()
    run.add_argument("--reuse", help="复核当日同一修订、参数及日期的盘后模拟任务")
    run.add_argument("--refresh", action="store_true", help="强制重算，仍受单日发送去重约束")
    args = cli.parse_args()
    now = datetime.now(paper.CHINA)
    day = now.date().isoformat()
    folder = binding.directory()
    if args.check_binding:
        binding.load(folder)
        return 0
    with state.exclusive(folder) as db:
        receipt = delivery.lookup(db, day)
        if args.status:
            print(f"{day} · {paper.GROUP} · " + (LABELS[receipt[0]] if receipt else "今天尚未投递"))
            if receipt:
                print(receipt[2], receipt[3], "code", receipt[1])
            return 0
        send = args.send or args.retry_rejected
        if not paper.eligible(now):
            print("尚未收盘或交易所休市，本次不运行、不发送。")
            return 0
        if args.retry_rejected and (not receipt or receipt[0] not in ("rejected", "unreachable")):
            sys.exit("没有可重试的明确失败记录。")
        if send and receipt and not args.retry_rejected:
            print(f"{day} · {LABELS[receipt[0]]}，未重复发送。")
            return 0 if receipt[0] == "accepted" else 1
        project = args.project.resolve()
        if not (project / "backend/quantradar2/dynamic_prepared.py").is_file():
            sys.exit("请指定已安装完整大 QMT 适配器的 QuantRadar2 目录。")
        sys.path.insert(0, str(project / "backend"))
        result = state.compute(db, project, day, reuse=args.reuse, refresh=args.refresh)
        print(result.text, flush=True)
        if not send:
            print("仅本机预览，未发送。")
            return 0
        status, code = delivery.deliver(
            db, result, binding.load(folder), retry_rejected=args.retry_rejected
        )
        print(f"「{paper.GROUP}」· {LABELS[status]} · code {code}")
        return 0 if status == "accepted" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, ValueError, RuntimeError, OSError, sqlite3.Error):
        sys.exit("盘后处理未完成。请用 --status 核对回执，并检查机器人绑定、运行锁及本机配置。")
