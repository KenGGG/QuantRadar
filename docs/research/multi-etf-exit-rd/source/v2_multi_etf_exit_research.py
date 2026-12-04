"""Real model-directed, fixed-entry seven-ETF exit research; bounded and offline."""
import argparse
from dataclasses import asdict
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'backend'), str(ROOT/'scripts')]
from quantradar2.etf_exit_research import simulate, audit
from quantradar2.pattern_research.contracts import Hypothesis, ExperimentFeedback, Trace

OUT = ROOT/'docs/research/multi-etf-exit-rd'
PARENT = ROOT/'docs/research/hj-seven-holding-study'
POOL = {'510050.XSHG':'上证50', '510300.XSHG':'沪深300', '510500.XSHG':'中证500',
        '512100.XSHG':'中证1000', '588000.XSHG':'科创50', '159915.XSHE':'创业板', '159949.XSHE':'创业板50'}
SPACE = {'hold':[f'hold_{n}' for n in [10,20,40,60,90,120]],
         'trail':[f'trail_{p}' for p in [.04,.05,.06,.08,.10,.12]],
         'profit':[f'profit_{p}' for p in [.05,.10,.15,.20,.25,.30]],
         'ma':[f'ma_{n}' for n in [10,15,20,25,30]],
         'nohigh':[f'nohigh_{n}' for n in [5,10,15,20,25,30]], 'stall':['stall_1.5']}
PERIODS = {'development':('2019-01-01','2022-12-30'), 'validation':('2023-01-01','2026-10-14'),
           'full':('2019-01-01','2026-10-14')}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load():
    entries = pd.read_csv(PARENT/'current_signals.csv')
    assert len(entries) == 112 and entries.event_id.is_unique
    calendar = json.loads((PARENT/'data-check/calendar.json').read_text(encoding='utf-8'))
    frames, actions = {}, {}
    for symbol in POOL:
        f = pd.DataFrame(json.loads((PARENT/'data-check'/(symbol+'-bars.json')).read_text(encoding='utf-8')))
        frames[symbol] = f[f.date <= '2026-10-14'].sort_values('date').set_index('date')
        file = (ROOT/'docs/research/hj-etf-02/verified_actions.json') if symbol == '510500.XSHG' else PARENT/'data-check'/(symbol+'-actions.json')
        actions[symbol] = json.loads(file.read_text(encoding='utf-8'))
        # Verify inherited rule, including cooldown anchored on accepted signals,
        # irrespective of whether a subsequent account could actually enter.
        sampled = frames[symbol].loc['2018-11-01':]
        ratio = sampled.amount / sampled.amount.shift(1).rolling(20).mean()
        last = -999999
        expected = []
        for i, day in enumerate(sampled.index):
            if day >= '2019-01-01' and ratio.iloc[i] >= 2 and i-last > 60:
                last = i
                if i+1 < len(sampled):
                    expected.append((day, sampled.index[i+1]))
        actual = entries[entries.symbol == symbol]
        assert set(expected) == set(zip(actual.signal_date, actual.entry_date)), symbol
    return entries, calendar, frames, actions


def evaluate(inputs, rule, period, stop=.08, detail=False):
    entries, calendar, frames, actions = inputs
    results = []
    key = rule+('_nostop' if stop is None else '')
    target = OUT/'experiments'/period/key
    if (target/'SUMMARY.json').exists() and (not detail or all((target/s/'daily.csv').exists() for s in POOL)):
        return json.loads((target/'SUMMARY.json').read_text(encoding='utf-8'))
    for symbol in POOL:
        result, daily, fills, trades, events = simulate(frames[symbol], actions[symbol],
            entries.loc[entries.symbol == symbol, 'entry_date'].tolist(), calendar,
            *PERIODS[period], rule, stop=stop,
            valuation_gaps=['2021-02-08'] if symbol=='159915.XSHE' else [])
        audit(daily, fills, events)
        result.update(symbol=symbol, name=POOL[symbol], ledger_verified=True,
                      gap_policy='2021-02-08 missing; last-close valuation only, no orders/decisions' if symbol=='159915.XSHE' else None,
                      action_quality='issuer verified conditional' if symbol == '510500.XSHG' else 'QMT unqualified; unknown payments withheld')
        results.append(result)
        if detail:
            location = target/symbol
            location.mkdir(parents=True, exist_ok=True)
            daily.to_csv(location/'daily.csv', index=False)
            fills.to_csv(location/'fills.csv', index=False)
            write(location/'trades.json', trades)
            write(location/'events.json', events)
    answer = dict(rule=rule, stop=stop, period=period,
        macro_total_return=float(np.mean([r['total_return'] for r in results])),
        median_total_return=float(np.median([r['total_return'] for r in results])),
        worst_fund_return=min(r['total_return'] for r in results),
        worst_fund_drawdown=min(r['max_drawdown'] for r in results), funds=results,
        formal_qualified=False)
    write(target/'SUMMARY.json', answer)
    return answer


def check_native(inputs):
    entries, calendar, frames, actions = inputs
    result, daily, fills, _, events = simulate(frames['510500.XSHG'], actions['510500.XSHG'],
        entries.loc[entries.symbol == '510500.XSHG', 'entry_date'].tolist(), calendar,
        *PERIODS['full'], 'hold_60')
    audit(daily, fills, events)
    old = pd.read_csv(ROOT/'docs/research/etf-exit-auto-demo/runs/baseline/daily_records.csv')
    assert daily.date.tolist() == old.date.str[:10].tolist()
    errors = {name: float(np.max(abs(daily[name].to_numpy()-old[other].to_numpy())))
        for name, other in [('cash','cash'),('receivable','dividend_receivable'),
                            ('positions_value','positions_value'),('total_value','total_value')]}
    write(OUT/'native-baseline-parity.json', errors)
    assert max(errors.values()) < 1e-5, errors
    return result


def freeze():
    sources = [PARENT/'current_signals.csv', PARENT/'data-check/calendar.json',
               ROOT/'docs/research/hj-etf-02/verified_actions.json', Path(__file__),
               ROOT/'backend/quantradar2/etf_exit_research.py',
               ROOT/'backend/quantradar2/pattern_research/contracts.py']
    sources += [PARENT/'data-check'/(symbol+suffix) for symbol in POOL for suffix in ['-bars.json','-actions.json']]
    sources += [OUT/'supplement-159915-20210208.json']
    contract = dict(pool=POOL, signals=112, periods=PERIODS, search_space=SPACE,
        entry='inherited amount>=2*previous20 mean; accepted-signal observed-record gap>60; next open',
        objective='equal-weight mean of seven separate non-overlapping account total returns on DEVELOPMENT only',
        initial_cash_per_independent_account=500000, allocation=.99, hard_stop=.08,
        execution='close decisions->next open; fixed expiry->close; 100-share entry lots; FixedSlippage(.001) half/side then compatibility np.round tick; commission3bp/min5',
        rd_agent='RD-Agent/core/proposal.py@484776c211e4fbbeef03e0ec00d6bbee7362a4f4; locally adapted Hypothesis/ExperimentFeedback/Trace',
        unknown_payments='accrued NAV receivable, never available for investment; unqualified QMT actions for six funds',
        missing_bar='159915 2021-02-08: service returns flat zero-volume bar, not treated as evidence of tradability; diagnostic last-close mark only, no orders/decisions; test excluding159915',
        bounds='two real model rounds; <=6 family parameter trials per round; later period not shown to model or Optuna',
        prior_history_seen=True, formal_qualified=False,
        source_hashes={str(p.relative_to(ROOT)):digest(p) for p in sources})
    file = OUT/'CONTRACT.json'
    if file.exists():
        assert json.loads(file.read_text(encoding='utf-8')) == json.loads(json.dumps(contract)), 'Frozen study changed'
    else:
        write(file, contract)
        for p in sources:
            if p.suffix == '.py':
                target = OUT/'source'/p.name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(p.read_bytes())
    return contract


def run():
    import optuna
    from quantradar2.hermes import analyze
    contract = freeze()
    inputs = load()
    check_native(inputs)
    baseline = evaluate(inputs, 'hold_60', 'development')
    controls = [baseline, evaluate(inputs, 'hold_20', 'development'),
                evaluate(inputs, 'hold_60', 'development', stop=None)]
    trace = Trace()
    feedback, tested, selected = controls.copy(), set(), []
    for iteration in (1,2):
        record = OUT/f'iteration-{iteration}.json'
        if record.exists():
            saved = json.loads(record.read_text(encoding='utf-8'))
        else:
            model_dir = OUT/'models'/str(iteration)
            response_file = model_dir/'response.json'
            allowed = [family for family in SPACE if family not in tested]
            evidence = dict(contract=contract, development_only=feedback,
                forbidden='Do not change entry rule, ETF pool, costs, hard stop, development cutoff or inspect validation.',
                task='Choose one previously untested exit family and explain the falsifiable cross-ETF hypothesis. Optuna will search its frozen parameters. Return parameters containing family only.')
            if response_file.exists():
                proposal = json.loads(response_file.read_text(encoding='utf-8'))
            else:
                proposal = analyze(json.dumps(evidence, ensure_ascii=False), model_dir,
                    allowed={'family':allowed}, timeout=180)
                write(response_file, proposal)
            if proposal['decision'] != 'continue':
                write(OUT/'MODEL_STOP.json', proposal)
                break
            family = proposal['parameters'].get('family')
            if family not in allowed or set(proposal['parameters']) != {'family'}:
                raise ValueError('Invalid model proposal; preserved response')
            hypothesis = Hypothesis(proposal['next_step'], proposal['conclusion'])
            study = optuna.create_study(study_name=f'round-{iteration}-{family}', direction='maximize',
                storage='sqlite:///'+(OUT/'optuna.sqlite3').as_posix(), load_if_exists=True,
                sampler=optuna.samplers.GridSampler({'rule':SPACE[family]}, seed=6018))
            def objective(trial):
                rule = trial.suggest_categorical('rule', SPACE[family])
                result = evaluate(inputs, rule, 'development')
                trial.set_user_attr('result_path', str((OUT/'experiments/development'/rule/'SUMMARY.json').relative_to(ROOT)))
                return result['macro_total_return']
            completed = len(study.get_trials(states=(optuna.trial.TrialState.COMPLETE,)))
            if completed < len(SPACE[family]):
                study.optimize(objective, n_trials=len(SPACE[family])-completed)
            candidate = evaluate(inputs, study.best_params['rule'], 'development')
            improvements = sum(r['total_return'] > b['total_return'] for r,b in zip(candidate['funds'],baseline['funds']))
            improvement = candidate['macro_total_return']-baseline['macro_total_return']
            accepted = improvement > 0 and improvements >= 4
            review = ExperimentFeedback(reason=f'Development macro return delta={improvement:.6f}; improved funds={improvements}/7; later period not inspected',
                decision=accepted, code_change_summary='Fixed strategy code; exit parameters only',
                eda_improvement=f'Candidate {candidate["rule"]}; ledger audited for all7')
            saved = dict(iteration=iteration, proposal=proposal, hypothesis=asdict(hypothesis),
                family=family, selected=candidate, feedback=asdict(review), trials=len(SPACE[family]))
            write(record, saved)
        tested.add(saved['family'])
        selected.append(saved['selected'])
        feedback.append(saved)
        trace.record(dict(id=f'iteration-{iteration}', hypothesis=saved['hypothesis'], rule=saved['selected']['rule']),
                     ExperimentFeedback(**saved['feedback']))
        write(OUT/'TRACE.json', dict(hist=[dict(experiment=e, feedback=asdict(f)) for e,f in trace.hist], dag_parent=trace.dag_parent))
        print('ROUND '+str(iteration)+' '+saved['selected']['rule'], flush=True)
    # Winner locked strictly before later-period results are computed.
    eligible = [r for r in controls if r['stop']==.08] + [s['selected'] for s in feedback[len(controls):] if s['feedback']['decision']]
    winner = max(eligible, key=lambda r:r['macro_total_return'])['rule']
    write(OUT/'SELECTION.json', dict(rule=winner, based_on='development only; best fixed8%-stop control included; candidate must improve macro and >=4 of7 vs fixed60',
          validation_used=False, candidate_rules=[r['rule'] for r in selected]))
    comparisons = []
    finalists = [('hold_20',.08),('hold_60',.08),('hold_60',None)]
    finalists += [(r['rule'],.08) for r in selected]
    for rule, stop in dict.fromkeys(finalists):
        for period in PERIODS:
            comparisons.append(evaluate(inputs, rule, period, stop=stop, detail=True))
    # Leave-one-ETF-out development selection among tested rules; report held ETF
    # on later history without using its development return for that selection.
    dev = [r for r in comparisons if r['period']=='development' and r['stop']==.08]
    later = {r['rule']:r for r in comparisons if r['period']=='validation' and r['stop']==.08}
    loo = []
    for symbol in POOL:
        choice = max(dev, key=lambda r:np.mean([f['total_return'] for f in r['funds'] if f['symbol']!=symbol]))
        item = next(f for f in later[choice['rule']]['funds'] if f['symbol']==symbol)
        base = next(f for f in later['hold_60']['funds'] if f['symbol']==symbol)
        loo.append(dict(symbol=symbol, name=POOL[symbol], selected_rule=choice['rule'],
            validation_return=item['total_return'], baseline_return=base['total_return'],
            delta=item['total_return']-base['total_return']))
    write(OUT/'LEAVE_ONE_ETF_OUT.json', dict(results=loo,
        limitation='Family proposals used all-fund development evidence. Leave-one-out is conditional parameter/finalist robustness, not a fully nested unseen-ETF search.'))
    assert all(digest(ROOT/path)==sha for path,sha in contract['source_hashes'].items())
    write(OUT/'RESULTS.json', dict(selection=winner, comparisons=comparisons, leave_one_out=loo,
        input_hashes_unchanged=True, formal_qualified=False, model_calls=len(selected)))
    pd.DataFrame([dict(period=r['period'], rule=r['rule'], stop=r['stop'], **{k:v for k,v in f.items() if k not in ['rule','stop']})
        for r in comparisons for f in r['funds']]).to_csv(OUT/'fund-comparisons.csv', index=False, encoding='utf-8-sig')
    print('COMPLETE '+str(OUT/'RESULTS.json'), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['run','check'])
    args = p.parse_args()
    if args.action == 'check':
        print(check_native(load()))
    else:
        run()
