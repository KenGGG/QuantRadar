"""All paper2 numeric targets, preserving null metrics and failed combinations."""
from pathlib import Path
import json,math,hashlib
import numpy as np
BASE=Path(__file__).resolve().parents[1]/'var/quantradar2/research/hmm-papers'
ROOT=Path(__file__).resolve().parents[1]

def main():
    model_source=BASE/'timing-models-v3/result.json'
    control_source=BASE/'timing-controls-v2/result.json'
    models=json.loads(model_source.read_text())['records']
    controls=json.loads(control_source.read_text())['records'];byid={r['id']:r for r in models}
    metrics=['win_pct','opens','closes','return_pct','annual_pct','drawdown_pct','sharpe','cost_cny','return_drawdown']
    values={};screen=[];selected=[]
    def put(table,row,m):
        for key,value in m.items():values[(table,row,key)]=value
    def avg(rows,key):
        vals=[r.get(key) for r in rows]
        return float(np.mean(vals)) if vals and all(v is not None and math.isfinite(v) for v in vals) else None
    features=list(dict.fromkeys(r['features'][0] for r in models if r['market']=='CSI300' and len(r['features'])==1))
    for feature in features:
        rows=[r for r in models if r['market']=='CSI300' and r['features']==[feature]]
        scores=[r.get('static_feature_score') for r in rows];complete=len(rows)==12 and all(v is not None for v in scores)
        score=float(np.mean(scores)) if complete else None
        available=[v for v in scores if v is not None]
        average={k:avg([r['variants']['static']['metrics'] if r['variants'] else {} for r in rows],k) for k in metrics}
        passes=score is not None and score>5 and average['drawdown_pct'] is not None and average['drawdown_pct']<30 and average['sharpe'] is not None and average['sharpe']>1
        if passes:selected.append(feature)
        screen.append({'feature':feature,'required_combinations':12,'valid_scores':len(available),'score':score,
          'available_case_score_diagnostic':float(np.mean(available)) if available else None,'average':average,'selected':passes,
          'failure_reason':None if complete else 'At least one required combination failed or has no closed trade, making win rate/score undefined.'})
        put('table1',feature,{'score':score});put('table2',feature+'.average',average)
        valid=[r for r in rows if r['variants']]
        best=max(valid,key=lambda r:r['variants']['static']['metrics']['return_pct']) if valid else None
        if best:
            put('table2',feature+'.parentheses_best_return',best['variants']['static']['metrics'])
            put('table2',feature,{'star_state_count':best['states']})
    pools=[]
    for market,states,table,modes in [('CSI300',9,'table3',{'dynamic':'dynamic_3_to_4','static':'static_3','oracle':'static_4_oracle'}),
                                     ('SP500',4,'table4',{'static':'static_2','oracle':'static_3_oracle'})]:
        record=byid[f'{market}-published_six-{states}']
        for mode,row in modes.items():
            variant=record['variants'][mode];put(table,row,variant['metrics'])
            pools.append({'row':row,'model':record['id'],'mode':mode,'local_initial_pool':variant['initial_pool'],'local_terminal_pool':variant['terminal_pool'],'future_information':mode=='oracle'})
    groups={'HMM':[r['variants']['static']['metrics'] for r in models if r['market']=='CSI300' and len(r['features'])==6 and r['variants']],
      'MA':[r['metrics'] for r in controls if r['market']=='CSI300' and '-MA' in r['id']],
      'kmeans':[r['metrics'] for r in controls if r['market']=='CSI300' and 'kmeans' in r['id'] and r['id'].endswith('-static')]}
    paper_control_annual={}
    for name,rows in groups.items():
      if name in {'MA','kmeans'}:
        # The displayed cumulative/annual pairs admit the inclusive 1094-day window.
        linear=[r['return_pct']*365/1094 for r in rows]
        for label,aggregate in [('Avg',np.mean),('Max',np.max),('Min',np.min),('SD',np.std)]:
            paper_control_annual[name+'.'+label]=float(aggregate(linear))
      for key in metrics:
        vals=[r[key] for r in rows]
        if any(v is None for v in vals):continue
        for label,value in [('Avg',np.mean(vals)),('Max',np.max(vals)),('Min',np.min(vals)),('SD',np.std(vals,ddof=0))]:
            values[('table5',name+'.'+label,key)]=float(value)
    targets=json.loads((ROOT/'docs/research/hmm-papers/targets.json').read_text(encoding='utf-8'))['targets'];comparison=[]
    for target in [t for t in targets if t['paper']==2]:
        local=values.get((target['table'],target['row'],target['metric']))
        delta=local-target['displayed_value'] if local is not None else None
        entry={**target,'local_value':local,'difference':delta,
          'status':'unavailable' if local is None else 'matched_display_precision' if abs(delta)<=target['tolerance_display_units'] else 'different',
          'metric_qualification':'Local actual-calendar CAGR; paper annualization inconsistent' if target['metric']=='annual_pct' else None}
        if target['table']=='table5' and target['metric']=='annual_pct' and target['row'] in paper_control_annual:
            value=paper_control_annual[target['row']]
            difference=value-target['displayed_value']
            entry['paper_convention_diagnostic']={
                'convention':'Cumulative return × 365 / 1094 inclusive calendar days, then aggregate',
                'local_value':value,'difference':difference,
                'within_display_tolerance':abs(difference)<=target['tolerance_display_units'],
                'within_provisional_half_point':abs(difference)<=.5,
            }
        comparison.append(entry)
    output={'strict_reproduction_accepted':False,'feature_screen':screen,'locally_selected_features':selected,
      'local_composite_status':'NO_FEATURES_QUALIFY_WITH_ALL12_VALID_SCORES' if not selected else 'LOCAL_SELECTED_BRANCH_REQUIRED',
      'published_six_branch':'Independently fixed to published features; never substituted for failed local selection.',
      'published_pool_cardinalities_not_forced':pools,'comparison':comparison,
      'counts':{s:sum(r['status']==s for r in comparison) for s in ['unavailable','different','matched_display_precision']},
      'assumptions':['Static train-end pool primary for feature/control grid; dynamic and future-oracle exported separately.',
        'No closed trades means undefined win rate; no0/100 imputation to fabricate AHP score.',
        'Table5 SD uses population definition; sample SD is an unresolved author convention.',
        'Parenthesized best-return row is retrospective evaluation selection, matching the published table role; not a live model choice.'],
      'sources':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [model_source,control_source,Path(__file__)]}}
    (BASE/'PAPER2_COMPARISON_BR.json').write_text(json.dumps(output,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'counts':output['counts'],'local_selected':selected}))

if __name__=='__main__':main()
