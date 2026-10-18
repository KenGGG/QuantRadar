"""Bounded fixed-entry ETF exit demonstration; never writes parent studies."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'backend'), str(ROOT / 'scripts')]
PARENT = ROOT / 'docs/research/hj-etf-02-exit-discovery'
OUT = ROOT / 'docs/research/etf-exit-auto-demo'


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False), encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def account(key, rule):
    import numpy as np
    import pandas as pd
    from v2_hj_etf02 import OfflineProvider, SettlementEngine
    from bullet_trade.data.api import set_data_provider
    from bullet_trade.core.analysis import generate_report
    from quantradar2.runner import plain
    design = json.loads((PARENT / 'DESIGN.json').read_text(encoding='utf-8'))
    source = ROOT / 'examples/v2/hj_etf_exit_discovery.py'
    assert digest(source) == design['source_sha256']
    target = OUT / 'runs' / key
    if (target / 'DONE.json').exists():
        result = json.loads((target / 'DONE.json').read_text(encoding='utf-8'))
        assert result['rule'] == rule
        return result
    target.mkdir(parents=True, exist_ok=True)
    extras = dict(rule=rule, hard_stop=True, entry_dates=design['entry_dates'],
                  sessions=design['sessions'], actions=design['actions'])
    write(target / 'request.json', extras)
    (target / 'strategy.py').write_bytes(source.read_bytes())
    bootstrap = target / 'bootstrap.py'
    bootstrap.write_text('exec(compile(open(' + repr(str(target / 'strategy.py')) +
        ",encoding='utf-8').read(),'exit-demo','exec'),globals())\n" +
        "_init=initialize\ndef initialize(context):\n    from datetime import date\n    set_option('fq_ref_date',date(2026,10,14))\n    _init(context)\n", encoding='utf-8')
    provider = OfflineProvider(PARENT / 'prepared', None)
    set_data_provider(provider)
    result = SettlementEngine(strict_data=True, strategy_file=str(bootstrap), start_date='2019-01-01',
        end_date='2026-10-14', frequency='day', initial_cash=500000, benchmark='510500.XSHG',
        extras=extras, log_file=str(target / 'backtest.log')).run()
    assert not provider._connection.errors
    assert '[ERROR]' not in (target / 'backtest.log').read_text(encoding='utf-8')
    generate_report(result, output_dir=str(target), gen_images=False, gen_csv=True, gen_html=False)
    write(target / 'corporate_events.json', plain(result.get('events', [])))
    daily = pd.read_csv(target / 'daily_records.csv')
    trades = pd.read_csv(target / 'trades.csv')
    values = np.r_[500000., daily.total_value.to_numpy()]
    assert np.max(abs(daily.cash + daily.positions_value + daily.dividend_receivable - daily.total_value)) < 1e-5
    # Independently reconstruct cash, receivables and shares from native fills/events.
    ledger = pd.DataFrame(0., index=daily.date.str[:10], columns=['cash', 'receivable', 'shares'])
    for _, fill in trades.iterrows():
        day = str(fill.iloc[0])[:10]
        ledger.loc[day, 'cash'] -= float(fill.iloc[2])*float(fill.iloc[3])+float(fill.cost)
        ledger.loc[day, 'shares'] += float(fill.iloc[2])
    for event in plain(result.get('events', [])):
        day = str(event['strategy_time'])[:10]
        if event['event_type'] == '\u73b0\u91d1\u5206\u7ea2':
            ledger.loc[day, 'receivable'] += float(event['cash_in'])
        elif event['event_type'] == 'dividend_payment':
            ledger.loc[day, 'cash'] += float(event['amount'])
            ledger.loc[day, 'receivable'] -= float(event['amount'])
        elif event['event_type'] == '\u62c6\u5206/\u9001\u8f6c':
            ledger.loc[day, 'shares'] += float(event['new_amount'])-float(event['old_amount'])
    ledger = ledger.cumsum()
    ledger.cash += 500000
    assert np.max(abs(ledger.cash.to_numpy()-daily.cash.to_numpy())) < 1e-5
    assert np.max(abs(ledger.receivable.to_numpy()-daily.dividend_receivable.to_numpy())) < 1e-5
    from quantradar2.prepared import load_snapshot, decode_frame
    dataset, _ = load_snapshot(PARENT / 'prepared')
    closes = decode_frame(dataset['prices']['510500.XSHG']['raw']).loc[ledger.index].close.to_numpy()
    assert np.max(abs(ledger.shares.to_numpy()*closes-daily.positions_value.to_numpy())) < 1e-5
    buys = trades[trades.iloc[:, 2] > 0]
    assert set(buys.iloc[:, 0].str[:10]).issubset(set(design['entry_dates']))
    answer = dict(key=key, rule=rule, total_return=float(values[-1]/500000-1),
        annual_return=float((values[-1]/500000)**(250/len(daily))-1),
        max_drawdown=float((values/np.maximum.accumulate(values)-1).min()),
        end_value=float(values[-1]), fees=float(trades.cost.sum()), buy_fills=len(buys),
        skipped_signals=len(design['entry_dates'])-len(buys),
        holding_fraction=float((daily.positions_value > 0).mean()),
        independent_ledger_verified=True,
        qualification='conditional historical diagnostic; not formally qualified',
        engine='native BulletTrade SettlementEngine; local research account, not API queue run')
    write(target / 'DONE.json', answer)
    return answer


def run_account(key, rule):
    target = OUT / 'console' / (key + '.log')
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('wb') as log:
        subprocess.run([sys.executable, __file__, 'account', '--key', key, '--rule', rule],
                       stdout=log, stderr=subprocess.STDOUT, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return json.loads((OUT / 'runs' / key / 'DONE.json').read_text(encoding='utf-8'))


def demonstrate():
    import optuna
    from quantradar2.hermes import analyze
    OUT.mkdir(parents=True, exist_ok=True)
    tracked = [PARENT / 'DESIGN.json', ROOT / 'examples/v2/hj_etf_exit_discovery.py',
               ROOT / 'scripts/v2_hj_etf02.py'] + sorted((PARENT / 'prepared').rglob('*'))
    identities = {str(p.relative_to(ROOT)): digest(p) for p in tracked if p.is_file()}
    contract = dict(symbol='510500.XSHG', start='2019-01-01', end='2026-10-14',
        initial_cash=500000, entry='inherited frozen turnover >= previous20 mean *2; 60-record signal cooldown; next open',
        objective='maximize same-period total return net of costs', hard_stop=.08,
        scope='historical selection demonstration, no unseen validation or universal optimum',
        source_hashes=identities, families=['hold', 'trail', 'ma', 'nohigh'])
    path = OUT / 'CONTRACT.json'
    if path.exists():
        assert json.loads(path.read_text(encoding='utf-8')) == contract
    else:
        write(path, contract)
    study = optuna.create_study(study_name='fixed-entry-exit-demo', direction='maximize',
        storage='sqlite:///' + (OUT / 'optuna.sqlite3').as_posix(), load_if_exists=True,
        sampler=optuna.samplers.TPESampler(seed=6018))
    evidence = [run_account('baseline', 'hold_60')]
    for iteration in (1, 2):
        record = OUT / f'iteration-{iteration}.json'
        if record.exists():
            evidence.append(json.loads(record.read_text(encoding='utf-8'))['account'])
            continue
        model_dir = OUT / 'models' / str(iteration)
        response_path = model_dir / 'response.json'
        if response_path.exists():
            proposal = json.loads(response_path.read_text(encoding='utf-8'))
        else:
            proposal = analyze(json.dumps(dict(contract=contract, feedback=evidence,
                instruction='Choose one exit family for the next real experiment. Entry rules remain frozen. Only family parameter allowed.'), ensure_ascii=False),
                model_dir, allowed={'family': contract['families']}, timeout=180)
            write(response_path, proposal)
        family = proposal['parameters'].get('family')
        if proposal['decision'] != 'continue':
            write(OUT / 'MODEL_STOP.json', proposal)
            break
        if family not in contract['families']:
            raise ValueError('Model must select an allowed family; inspect preserved response')
        # Interrupted/error trials cannot be treated as successful objectives.
        for old in study.get_trials(states=(optuna.trial.TrialState.RUNNING,)):
            study.tell(old.number, state=optuna.trial.TrialState.FAIL)
        trial = study.ask()
        if family == 'trail':
            value = trial.suggest_float('trail', .04, .12, step=.01)
        else:
            # Frozen prepared history supports the inherited MA10/20/30 family.
            ranges = {'hold': (10, 120, 10), 'ma': (10, 30, 5), 'nohigh': (5, 30, 5)}
            write(OUT / 'SEARCH_BOUNDS.json', dict(integer_ranges=ranges, trail=[.04, .12, .01],
                amendment='MA60 failed causal history check; retained as FAIL, MA bounded to supported <=30. No failed return ranked.'))
            low, high, step = ranges[family]
            value = trial.suggest_int(family, low, high, step=step)
        rule = family + '_' + str(round(value, 4))
        key = f'iteration-{iteration}'
        previous = OUT / 'runs' / key
        if previous.exists() and not (previous / 'DONE.json').exists():
            key += f'-retry-{trial.number}'
        try:
            answer = run_account(key, rule)
        except Exception:
            study.tell(trial, state=optuna.trial.TrialState.FAIL)
            raise
        study.tell(trial, answer['total_return'])
        write(record, dict(iteration=iteration, model=proposal, trial=trial.number, account=answer))
        evidence.append(answer)
        print(json.dumps(answer), flush=True)
    assert all(digest(ROOT / name) == value for name, value in identities.items())
    parity = {p.name: digest(p) == digest(PARENT / 'runs/hold_60' / p.name)
              for p in (OUT / 'runs/baseline').glob('*.csv')}
    assert len(parity) == 9 and all(parity.values())
    write(OUT / 'baseline-parity.json', parity)
    write(OUT / 'RESULTS.json', dict(contract=contract, accounts=evidence,
        best_tested=max(evidence, key=lambda r: r['total_return']), parent_inputs_unchanged=True))
    print('COMPLETE ' + str(OUT / 'RESULTS.json'), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['demo', 'account'])
    parser.add_argument('--key')
    parser.add_argument('--rule')
    args = parser.parse_args()
    if args.action == 'demo':
        demonstrate()
    else:
        account(args.key, args.rule)
