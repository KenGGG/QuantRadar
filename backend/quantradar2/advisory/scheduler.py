"""Process-local after-close worker with database-backed delivery claims."""

from threading import Event, Lock, Thread

from . import PORTFOLIO_ID
from . import calendar_rules as calendar
from .engine import AdvisoryEngine
from .store import AdvisoryStore


class AdvisoryScheduler:
    def __init__(self, store, runtime, *, engine=None, interval_seconds=60):
        if isinstance(store, AdvisoryStore):
            self.store = store
            research_store = None
        else:
            self.store = AdvisoryStore(runtime.root / "advisory.sqlite3")
            research_store = store
        self.engine = engine or AdvisoryEngine(self.store, runtime, research_store)
        self.interval_seconds = interval_seconds
        self._stop = Event()
        self._lifecycle = Lock()
        self._tick = Lock()
        self._thread = None
        self.last_checked_at = None
        self.last_result = None
        self._results = {}

    def start(self):
        with self._lifecycle:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = Thread(target=self._loop, name="advisory-after-close", daemon=True)
            self._thread.start()

    def close(self):
        with self._lifecycle:
            if self._thread is not None:
                self._stop.set()
                self._thread.join(timeout=15)

    def status(self, portfolio_id=PORTFOLIO_ID):
        portfolio = self.store.portfolio(portfolio_id)
        return dict(running=self._thread is not None and self._thread.is_alive() and not self._stop.is_set(),
                    auto_push_enabled=portfolio["auto_push_enabled"], push_time=portfolio["push_time"],
                    last_checked_at=self.last_checked_at, last_result=self._results.get(portfolio_id))

    def _loop(self):
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(self.interval_seconds)

    def tick(self, now=None):
        with self._tick:
            self.last_checked_at = calendar.local_time(now).isoformat()
            try:
                status = calendar.market_status(now)
                results = {}
                for portfolio in self.store.portfolios():
                    try:
                        outcome = (self._check_portfolio(portfolio, status, now) if status["is_trading_day"]
                                   else "非交易日，跳过")
                    except Exception:
                        outcome = "盘后任务核验失败，下次检查重试"
                    results[portfolio["id"]] = outcome
                self._results = results
                self.last_result = "；".join(results.values())
            except Exception:
                self._results = {}
                self.last_result = "盘后任务核验失败，下次检查重试"
            return self.last_result

    def _check_portfolio(self, portfolio, status, now):
        if not portfolio["auto_push_enabled"]:
            return "自动推送已关闭"
        if not status["can_push_now"] or status["now"][11:16] < portfolio["push_time"]:
            return "未到盘后推送时间"
        if self.store.accepted_formal(portfolio["id"], status["today"]):
            return "当日正式建议已推送"
        signal = self.engine.run(portfolio["id"], send_feishu=True, now=now, automatic=True)
        if signal.get("pending_data"):
            return signal["body"]
        if signal["kind"] == "warning" and signal["feishu_status"] == "suppressed":
            return "当日已推送预警，最新核验结果仅更新到工作台"
        return f"{signal['kind']} · {signal['feishu_status']}"
