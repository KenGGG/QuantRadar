"""Exercise execution gates without routing any orders."""
from datetime import date, datetime
from io import StringIO
import unittest

from decision import decision


class ExecutionGateTests(unittest.TestCase):
    def setUp(self):
        self.csv = "date,close\n2026-11-04,105\n2026-11-05,100\n2026-11-06,999\n"
        self.session = date(2026, 11, 6)
        self.now = datetime.fromisoformat("2026-11-06T10:00:00+08:00")
        self.snapshot = {
            "observed_at": self.now.isoformat(), "confirmed_us_close_date": "2026-11-05",
            "tradable": True, "target_pending": True, "weight": 0.0, "ask": 1.0, "fair_value": 1.0,
            "fair_value_verified": True,
        }

    def run_gate(self, qualified=True, sleeve=0.5, rule="hold", **patch):
        return decision("513500", self.session, StringIO(self.csv), rule, sleeve,
                        self.snapshot | patch, qualified, now=self.now)

    def test_same_date_excluded(self):
        self.assertEqual(self.run_gate()["index_close_date"], "2026-11-05")

    def test_monitor_is_default(self):
        self.assertEqual(self.run_gate(False)["instruction"], "WAIT")

    def test_freshness_and_tradability(self):
        self.assertEqual(self.run_gate(observed_at="2026-11-06T09:50:00+08:00")["instruction"], "WAIT")
        self.assertEqual(self.run_gate(tradable=False)["instruction"], "WAIT")

    def test_tranche_threshold_and_no_repeated_buy(self):
        self.assertEqual(self.run_gate(ask=1.01)["executable_sleeve_target"], 1.0)
        self.assertEqual(self.run_gate(ask=1.02)["executable_sleeve_target"], 0.5)
        self.assertEqual(self.run_gate(ask=1.02, weight=0.5)["instruction"], "WAIT")
        self.assertEqual(self.run_gate(ask=1.0201)["instruction"], "WAIT")

    def test_invalid_history_never_sells(self):
        self.assertEqual(self.run_gate(rule="ma:200", weight=0.5)["instruction"], "WAIT")
        self.csv = self.csv.replace("100", "0")
        self.assertEqual(self.run_gate(rule="ma:2", weight=0.5)["instruction"], "WAIT")

    def test_unverified_value_blocks_only_purchase(self):
        self.assertEqual(self.run_gate(fair_value_verified=False)["instruction"], "WAIT")
        sell = self.run_gate(rule="ma:2", weight=0.5, fair_value_verified=False)
        self.assertEqual(sell["instruction"], "EXIT")


if __name__ == "__main__":
    unittest.main()
