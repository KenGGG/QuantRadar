"""Special issuer events. Conservative post-delisting zero recovery is a stress assumption."""

SWAP_DATE = "2019-06-21"
SWAP_FROM = "000418.SZ"
SWAP_TO = "000333.SZ"
RATIO = 1.15144821
HAIRCUT = {
    "2019-10-16": "002477.SZ",
    "2020-01-07": "000018.SZ",
    "2021-04-12": "000662.SZ",
    "2023-08-16": "000671.SZ",
}


def corrected_engine():
    from quantradar2.compat_engine import JoinQuantBacktestEngine
    from quantradar2.dynamic_prepared import jq

    class StudyEngine(JoinQuantBacktestEngine):
        def _apply_dividends_for_day(self, trade_day):
            super()._apply_dividends_for_day(trade_day)
            day = trade_day.date().isoformat()
            cashbook = self.context.portfolio
            positions = cashbook.positions
            if not hasattr(self, "extra_events"):
                self.extra_events = []
            if day == SWAP_DATE and jq(SWAP_FROM) in positions:
                pos = positions.pop(jq(SWAP_FROM))
                old = pos.total_amount
                new = round(old * RATIO)
                newcode = jq(SWAP_TO)
                if newcode in positions:
                    incumbent = positions[newcode]
                    incumbent.avg_cost = (
                        incumbent.avg_cost * incumbent.total_amount + pos.avg_cost * old
                    ) / (incumbent.total_amount + new)
                    incumbent.acc_avg_cost = incumbent.avg_cost
                    incumbent.total_amount += new
                    incumbent.closeable_amount += new
                    incumbent.update_price(incumbent.price)
                else:
                    pos.security = newcode
                    pos.total_amount = new
                    pos.closeable_amount = new
                    pos.avg_cost *= old / new
                    pos.acc_avg_cost *= old / new
                    pos.update_price(pos.price * old / new)
                    positions[newcode] = pos
                self.extra_events.append([day, SWAP_FROM, old, SWAP_TO, new])
                cashbook.update_value()
            if day in HAIRCUT and jq(HAIRCUT[day]) in positions:
                retired = positions.pop(jq(HAIRCUT[day]))
                self.extra_events.append(
                    [day, HAIRCUT[day], retired.total_amount, "zero_recovery", 0]
                )
                cashbook.update_value()

    return StudyEngine
