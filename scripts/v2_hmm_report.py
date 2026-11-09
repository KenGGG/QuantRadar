"""Summarize immutable HMM results without promoting numerical matches."""
from pathlib import Path
import json
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'var/quantradar2/research/hmm-papers';DOCS=ROOT/'docs/research/hmm-papers'

def read(name):return json.loads((BASE/name).read_text(encoding='utf-8'))

def main():
    factor=read('stock-model-v2/result.json');native=read('native-run-v3/INDEPENDENT_AUDIT.json')
    models=read('timing-models-v3/independent-model-audit.json');p1=read('PAPER1_COMPARISON_WITH_INDUSTRY.json');p2=read('PAPER2_COMPARISON_BR.json')
    summary={'schema':2,'strict_reproduction_accepted':False,'live_trades':False,
      'schedule_authority':'docs/ACTIVE_PHASE.md',
      'stock_selection':{'factor_decisions':factor['decisions'],'IC_mean':factor['mean_IC'],'IC_std_ddof1':factor['std_IC_ddof1'],
        'positive_tolerance_converged':sum(r['positive_improvement_within_tolerance'] for r in factor['records']),
        'native':{k:native[k] for k in ['days','decisions','fills','buy_budget_checks','independent_source_entitlement_checks','arithmetic_and_causality_passed']},
        'replay_numeric_files':len(read('REPLAY-native-run-v3.json')['numeric_files']),'target_outcomes':p1['counts']},
      'market_timing':{'valid_models':models['models'],'failed_fits':models['failed_fits'],
        'accounts':sum(read(f'{folder}/independent-account-audit.json')['accounts'] for folder in ['timing-models-v3','timing-controls-v2','timing-interpretations-v2','timing-append-only-v2']),
        'native_ETF':read('timing-native-v5/independent-audit.json')['accounts'],
        'ETF_replay_numeric_files':len(read('REPLAY-timing-native-v5.json')['numeric_files']),
        'independent_XNYS_calendar':read('US_CALENDAR_AUDIT.json')['passed'],'target_outcomes':p2['counts']},
      'strict_gaps':['000926.SZ 97 pre-July2007 industry member-sessions; no future-label backfill',
        'Two held stock rights issues and original entitlement/quote vintages',
        'Original model/feature/state/annualization conventions and vendor data not fully specified'],
      'report':'docs/research/hmm-papers/REPORT.md'}
    (DOCS/'PROGRESS.json').write_text(json.dumps(summary,indent=2,ensure_ascii=False,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'paper1':p1['counts'],'paper2':p2['counts'],'strict_reproduction_accepted':False}))

if __name__=='__main__':main()
