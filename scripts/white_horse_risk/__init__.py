"""White Horse risk research on the frozen, file-only Big QMT panels."""

from pathlib import Path

from scripts.white_horse_long import BASE
from scripts.white_horse_long import read as read
from scripts.white_horse_long import save as save

ROOT = Path(__file__).resolve().parents[2]
RISK = BASE.parent / "white-horse-risk-20261229"
RESULTS = RISK / "results"
PREVIOUS = BASE / "results"
PERIODS = {
    "main": "主区间",
    "pre": "原记录以前",
    "old": "原 CSV 期",
    "current": "原起点至最新",
    "tail": "2016 至最新",
    "early": "早期分段",
    "long08": "2008 至最新",
    "long05": "2005 至最新",
}
BOOKS = {"strict": "严格5只", "legacy": "原复现版"}
