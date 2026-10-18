"""Independently reconcile native ledgers and summarize every frozen case."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/research/hj-etf-01-phase2'


def summarize():
    import numpy as np
    import pandas as pd
    design = json.loads((OUT / 'DESIGN.json').read_text(encoding='utf-8'))
    stress = json.loads((OUT / 'STRESS_DESIGN.json').read_text(encoding='utf-8'))['cases'] if (OUT / 'STRESS_DESIGN.json').exists() else []
    rows = []; verification = []; closed = []
    curves = {}
    trips = []
    supplemental = json.loads((OUT / 'SUPPLEMENTAL_DESIGN.json').read_text(encoding='utf-8'))['cases'] if (OUT / 'SUPPLEMENTAL_DESIGN.json').exists() else []
    for case in design['cases'] + stress + supplemental:
        key = case['key']; path = OUT / 'runs' / key
        if not (path / 'DONE.json').is_file():
            raise RuntimeError('Incomplete case: ' + key)
        daily = pd.read_csv(path / 'daily_records.csv')
        trades = pd.read_csv(path / 'trades.csv') if (path / 'trades.csv').is_file() else pd.DataFrame(columns=['数量', '价格'])
        positions = pd.read_csv(path / 'daily_positions.csv') if (path / 'daily_positions.csv').is_file() else pd.DataFrame()
        events = json.loads((path / 'corporate_events.json').read_text(encoding='utf-8'))
        values = np.r_[500000., daily.total_value.to_numpy()]
        dd = values / np.maximum.accumulate(values) - 1
        total = values[-1] / 500000 - 1
        annual = (1 + total) ** (250 / len(daily)) - 1
        mdd = float(dd.min())
        buys = trades[trades['数量'] > 0] if len(trades) else trades
        sells = trades[trades['数量'] < 0] if len(trades) else trades
        dividends = sum(float(e.get('cash_in', 0) or 0) for e in events if e.get('event_type') == '现金分红')
        split_delta = sum(float(e.get('new_amount', 0)) - float(e.get('old_amount', 0))
                          for e in events if e.get('event_type') == '拆分/送转')
        # Use exact fees, not the rounded Chinese display columns.
        cost = float(trades['cost'].sum()) if len(trades) else 0.
        ending_cash = 500000. - float((trades['数量'] * trades['价格']).sum()) - cost + dividends if len(trades) else 500000.
        held = positions[positions.code == '510500.XSHG'] if 'code' in positions else positions.iloc[:0]
        final_amount = float(held.iloc[-1].amount) if len(held) and str(held.iloc[-1].date)[:10] == str(daily.iloc[-1].date)[:10] else 0.
        share_balance = (float(trades['数量'].sum()) if len(trades) else 0.) + split_delta
        assert abs(ending_cash - daily.iloc[-1].cash) < 1e-5, (key, ending_cash, daily.iloc[-1].cash)
        assert abs(share_balance - final_amount) < 1e-6, (key, share_balance, final_amount)
        assert len(daily) == 1885 and daily.date.is_unique
        assert (daily.cash >= -1e-6).all()
        assert np.max(abs(daily.cash + daily.positions_value - daily.total_value)) < 1e-6
        assert (daily.positions_value <= daily.total_value + 1e-6).all()
        for _, trade in trades.iterrows():
            expected_fee = max(5 * case.get('cost_multiplier', 1), abs(trade['数量']) * trade['价格'] * .0003 * case.get('cost_multiplier', 1))
            assert abs(trade.commission - expected_fee) < 1e-8
            assert trade.tax == 0
        realized = float(sells.realized_pnl_net.sum()) if len(sells) else 0.
        if final_amount == 0:
            assert abs(realized - (values[-1] - 500000)) < 1e-5, (key, realized, values[-1])
        exposure_dates = set()
        for j, (_, buy) in enumerate(buys.iterrows()):
            sell = sells.iloc[j] if j < len(sells) else None
            entry_day = str(buy['时间'])[:10]
            exit_day = str(sell['时间'])[:10] if sell is not None else str(daily.iloc[-1].date)[:10]
            exposure_dates.update(d for d in daily.date.str[:10] if entry_day <= d <= exit_day)
            trips.append({'case': key, 'entry_time': buy['时间'], 'exit_time': sell['时间'] if sell is not None else None,
                          'entry_amount_yuan': float(buy['数量'] * buy['价格'] + buy.cost),
                          'net_pnl': float(sell.realized_pnl_net) if sell is not None else None,
                          'net_return_on_entry': float(sell.realized_pnl_net / (buy['数量'] * buy['价格'] + buy.cost)) if sell is not None else None,
                          'dividends_allocated': float(sell.allocated_distributions) if sell is not None else None,
                          'status': 'closed' if sell is not None else 'open_marked_to_market'})
        record = {'case': key, 'total_return': total, 'annual_return_250': annual, 'max_drawdown': mdd,
                  'calmar': annual / abs(mdd) if mdd < 0 else None, 'end_value': float(values[-1]),
                  'held_day_fraction': float((daily.positions_value > 0).mean()),
                  'exposure_session_fraction': len(exposure_dates) / len(daily),
                  'mean_capital_fraction': float((daily.positions_value / daily.total_value).mean()),
                  'buy_fills': len(buys), 'sell_fills': len(sells), 'closed_winrate': float((sells.realized_pnl_net > 0).mean()) if len(sells) else None,
                  'fees_yuan': cost, 'cash_dividends_yuan': dividends, 'terminal_shares': final_amount,
                  'threshold': case.get('threshold', 2), 'cooldown': case.get('cooldown', 60),
                  'stop_confirmations': (path / 'backtest.log').read_text(encoding='utf-8').count('HJ_STOP_CONFIRMED')}
        rows.append(record)
        verification.append({'case': key, 'daily_rows': len(daily), 'cash_reconciled': True,
                             'shares_reconciled': True, 'fees_recomputed': True, 'no_leverage': True,
                             'fully_closed_pnl_reconciled': final_amount == 0})
        for _, row in sells.iterrows():
            closed.append({'case': key, 'exit_time': row['时间'], 'shares_sold': -row['数量'],
                           'exit_price': row['价格'], 'net_pnl': row.realized_pnl_net,
                           'allocated_distributions': row.allocated_distributions})
        curves[key] = (daily.date.str[:10].tolist(), daily.total_value / 500000 - 1, dd[1:])
    primary = pd.read_csv(ROOT / 'docs/research/etf-volume-event-study/results/events_primary.csv')
    expected = primary[(primary.symbol == '510500.XSHG') & (primary.horizon == 20)].entry_date.tolist()
    actual = pd.read_csv(OUT / 'runs/signal_no_stop/trades.csv')
    actual = actual[actual['数量'] > 0]['时间'].str[:10].tolist()
    assert actual == expected, (actual, expected)
    # Mandatory evidence of corporate-action application in raw buy/hold.
    bh = json.loads((OUT / 'runs/buy_hold/corporate_events.json').read_text(encoding='utf-8'))
    assert len([e for e in bh if e['event_type'] == '现金分红']) == 4
    assert any(e.get('new_amount', 0) > e.get('old_amount', 0) for e in bh if e.get('new_amount') is not None)
    pd.DataFrame(rows).to_csv(OUT / 'portfolio_summary.csv', index=False)
    pd.DataFrame(closed).to_csv(OUT / 'closed_trades.csv', index=False)
    pd.DataFrame(trips).to_csv(OUT / 'round_trips.csv', index=False)
    (OUT / 'ledger_verification.json').write_text(json.dumps({'cases': verification,
        'phase1_primary_entry_dates_exact_match': True, 'buy_hold_cash_events': 4,
        'buy_hold_split_present': True}, indent=2), encoding='utf-8')
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    for field, title, name in [(1, 'Conditional portfolio model: cumulative return', 'equity.png'),
                                (2, 'Conditional portfolio model: daily closing drawdown', 'drawdown.png')]:
        fig, ax = plt.subplots(figsize=(11, 5), constrained_layout=True)
        for key in ['signal_no_stop', 'signal_stop8', 'buy_hold', 'cash', 'matched_state']:
            dates, returns, drawdown = curves[key]
            ax.plot(pd.to_datetime(dates), curves[key][field], label=key, linewidth=1.4)
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.set_title(title); ax.grid(alpha=.2); ax.legend(loc='best')
        fig.savefig(OUT / name, dpi=160); plt.close(fig)
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == '__main__':
    summarize()
