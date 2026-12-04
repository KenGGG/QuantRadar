"""Read-only view of actual ETF research artifacts; never launches jobs."""
import json
from pathlib import Path
import pandas as pd


def account_view(directory, stage, identity, period, cost, symbol):
    """Resolve only exact accounts already present in the validation registry."""
    folder = {2:'etf-entry-phase2',3:'etf-exit-phase3-close'}.get(stage)
    if folder is None:
        raise ValueError('Unknown stage')
    root = Path(directory).parent/folder
    registry = pd.read_csv(root/'VALIDATION.csv')
    key = 'config_key' if stage == 2 else 'label'
    match = registry[(registry[key] == identity)&(registry.period == period)&
                     (registry.cost_multiplier == cost)&(registry.symbol == symbol)]
    if len(match) != 1:
        raise ValueError('Unknown account')
    # All path components must be simple exact registry values.
    if any('/' in v or '\\' in v or v in ('.','..') for v in [identity,period,symbol]):
        raise ValueError('Invalid account')
    path = root/'validation'/identity/period/f'cost{cost}'/symbol
    def records(name):
        p = path/name
        return json.loads(pd.read_csv(p).to_json(orient='records')) if p.exists() else []
    return dict(summary=json.loads(match.to_json(orient='records'))[0],
                daily=records('daily.csv'),fills=records('fills.csv'),
                trades=json.loads((path/'trades.json').read_text(encoding='utf-8')) if (path/'trades.json').exists() else [],
                qualification='conditional diagnostic; not formally qualified')


def phase1_view(directory):
    directory = Path(directory)
    acceptance = directory/'ACCEPTANCE.json'
    if not acceptance.exists():
        return dict(status='not_run', accepted=False, accounts=[], curves=[])
    gate = json.loads(acceptance.read_text(encoding='utf-8-sig'))
    missing = []
    if (directory/'accounts.csv').is_file():
        accounts = pd.read_csv(directory/'accounts.csv')
    else:
        missing.append('accounts.csv')
        accounts = pd.DataFrame()
    # pandas NaN is not a valid JSON number; absent metrics stay null.
    rows = json.loads(accounts.to_json(orient='records'))
    curves = []
    trades = []
    for row in rows:
        if row['cost_multiplier'] != 1:
            continue
        path = directory/f"c{row['cooldown']}-cost1"/row['symbol']/'daily.csv'
        if not path.is_file():
            missing.append(path.relative_to(directory).as_posix())
            continue
        daily = pd.read_csv(path, usecols=['date', 'total_value'])
        curves.append(dict(symbol=row['symbol'], cooldown=row['cooldown'],
                           points=json.loads(daily.to_json(orient='records'))))
        trade_path = path.parent/'closed_trades.csv'
        if trade_path.exists():
            for trade in json.loads(pd.read_csv(trade_path).to_json(orient='records')):
                trades.append(dict(symbol=row['symbol'], cooldown=row['cooldown'], **trade))
    divergence_path = directory/'first-nav-divergence.json'
    stages = []
    for number, folder in [(2, 'etf-entry-phase2'), (3, 'etf-exit-phase3-close')]:
        root = directory.parent/folder
        def read_json(name):
            path = root/name
            return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else None
        validation = root/'VALIDATION.csv'
        report = root/'REPORT.md'
        stages.append(dict(stage=number, acceptance=read_json('ACCEPTANCE.json'),
            contract=read_json('CONTRACT.json'), trace=read_json('SEQUENTIAL_TRACE.json'),
            review=read_json('CONVERSATION_REVIEW.json'), freeze=read_json('CANDIDATE_FREEZE.json'),
            rolling=read_json('ROLLING_DEVELOPMENT.json'), cross_fund=read_json('CROSS_FUND.json'),
            accounts=json.loads(pd.read_csv(validation).to_json(orient='records')) if validation.exists() else [],
            report=report.read_text(encoding='utf-8-sig') if report.exists() else None))
    return dict(status='missing_evidence' if missing else 'accepted' if gate.get('phase1_accepted') else 'incomplete',
                accepted=bool(gate.get('phase1_accepted')) and not missing, missing_evidence=missing, stage=1,
                qualification='conditional diagnostic; not formally qualified',
                acceptance=gate, accounts=rows, curves=curves, trades=trades, stages=stages,
                first_divergences=json.loads(divergence_path.read_text(encoding='utf-8')) if divergence_path.exists() else [],
                model_feedback='available' if (directory/'models/phase1-review/response.json').exists() else 'unavailable',
                report=(directory/'REPORT.md').read_text(encoding='utf-8-sig'))
