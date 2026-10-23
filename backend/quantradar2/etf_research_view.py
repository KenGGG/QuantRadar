"""Read-only view of actual ETF research artifacts; never launches jobs."""
import json
from pathlib import Path
import pandas as pd


def phase1_view(directory):
    directory = Path(directory)
    acceptance = directory/'ACCEPTANCE.json'
    if not acceptance.exists():
        return dict(status='not_run', accepted=False, accounts=[], curves=[])
    gate = json.loads(acceptance.read_text(encoding='utf-8-sig'))
    accounts = pd.read_csv(directory/'accounts.csv')
    # pandas NaN is not a valid JSON number; absent metrics stay null.
    rows = json.loads(accounts.to_json(orient='records'))
    curves = []
    trades = []
    for row in rows:
        if row['cost_multiplier'] != 1:
            continue
        path = directory/f"c{row['cooldown']}-cost1"/row['symbol']/'daily.csv'
        daily = pd.read_csv(path, usecols=['date', 'total_value'])
        curves.append(dict(symbol=row['symbol'], cooldown=row['cooldown'],
                           points=json.loads(daily.to_json(orient='records'))))
        trade_path = path.parent/'closed_trades.csv'
        if trade_path.exists():
            for trade in json.loads(pd.read_csv(trade_path).to_json(orient='records')):
                trades.append(dict(symbol=row['symbol'], cooldown=row['cooldown'], **trade))
    divergence_path = directory/'first-nav-divergence.json'
    return dict(status='accepted' if gate.get('phase1_accepted') else 'incomplete',
                accepted=bool(gate.get('phase1_accepted')), stage=1,
                qualification='conditional diagnostic; not formally qualified',
                acceptance=gate, accounts=rows, curves=curves, trades=trades,
                first_divergences=json.loads(divergence_path.read_text(encoding='utf-8')) if divergence_path.exists() else [],
                model_feedback='available' if (directory/'models/phase1-review/response.json').exists() else 'unavailable',
                report=(directory/'REPORT.md').read_text(encoding='utf-8-sig'))
