"""HJ-ETF-ML-01: frozen inputs, causal features, purged annual walk-forward models.

All seven-fund ML datasets are explicitly diagnostic; only the existing 510500
settlement-qualified conditional account is replayed with BulletTrade.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'backend'),str(ROOT/'scripts')]
OUT=ROOT/'docs/research/hj-etf-ml-01'
PARENT=ROOT/'docs/research/hj-seven-holding-study'
SYMBOLS=['510050.XSHG','510300.XSHG','510500.XSHG','512100.XSHG','588000.XSHG','159915.XSHE','159949.XSHE']
HORIZONS=[10,20,40,60,120]
BASE=['ret5','ret20','ret60','vol20','over_ma10','over_ma20','over_ma60','dd60','amount_ratio','amount_trend']
STATIC=['entry_'+x for x in BASE]+['direction_'+str(i) for i in range(7)]
DYNAMIC=STATIC+BASE+['age','profit','peak_profit','from_peak','nohigh']

def write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,default=str,allow_nan=False),encoding='utf-8')

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def freeze():
    from importlib.metadata import version
    from quantradar2.runtime import engine_identity
    if (OUT/'CONFIG.json').exists():raise RuntimeError('Frozen configuration already exists')
    sources=[PARENT/'current_signals.csv',PARENT/'data-check/calendar.json']
    sources += [PARENT/'data-check'/(s+suffix) for s in SYMBOLS for suffix in ['-bars.json','-actions.json']]
    sources += [ROOT/'docs/research/hj-etf-02/verified_actions.json',ROOT/'docs/research/hj-etf-02-exit-discovery/prepared/dataset.json',ROOT/'scripts/v2_hj_etf02.py']
    sources += [ROOT/'scripts/v2_hj_ml01.py',ROOT/'examples/v2/hj_etf_ml01.py']
    c={'study':'HJ-ETF-ML-01','end':'2026-10-14','freeze_date':'2026-10-16','symbols':SYMBOLS,'n_signals':112,'horizons':HORIZONS,
       'entry_policy':'frozen 112 signal dates, no rescan or optimization','test_entry_years':list(range(2022,2027)),
       'embargo_sessions':10,'min_training_events':12,'min_training_dates':8,'initial_cash':500000,
       'model_A':'StandardScaler + Ridge(alpha=10) return/risk + LogisticRegression(C=.1) win, one shared model per horizon',
       'model_B':'StandardScaler + LogisticRegression(C=.1), net-up 5/10 sessions and 10-session drawdown <= -5%',
       'random_seed':20261016,'risk':{'min_predicted_win':.55,'max_predicted_mae':.15,'max_predicted_down_probability':.35,'validation_win_floor':.55,'validation_drawdown_ceiling':.20},
       'selection':'thresholds fixed ex ante for this run; previous-year validation reports pass/fail only, no test retuning',
       'fallback_A_horizon':20,'fallback_B_rule':'nohigh_10','B_global_holding_cap':None,
       'train_labels':'per-unit economic wealth, split factor and earned dividend; label costs proxy 0.001 each side + 3bp each side, no minimum fee',
       'diagnostic_adjustment':'QMT effective-date actions; 510500 uses saved issuer-verified exact actions; other actions NOT independently qualified',
       'not_independent_future':True,'versions':{n:version(n) for n in ['numpy','pandas','scikit-learn','scipy','joblib']},
       'sources':{str(p.relative_to(ROOT)):digest(p) for p in sources},'engine':engine_identity(),
       'portfolio_scope':'510500 six CONDITIONAL native accounts; six other funds BLOCKED, no assumed payment dates',
       'formal_qualified_money_backtest':False,'offline':True,'automatic_orders':False,'git_commit':False}
    write(OUT/'CONFIG.json',c)
    write(OUT/'GATE.json',{'training_scope':'seven-ETF diagnostic shared models, not certified financial training data',
       'funds':{s:{'status':'CONDITIONAL' if s=='510500.XSHG' else 'BLOCKED',
                   'reason':'issuer-verified amounts/split/payment dates; historical execution and payment minute assumed' if s=='510500.XSHG' else 'QMT actions available, but exact split/payment/absence validation incomplete; no fabricated inputs'} for s in SYMBOLS},
       'strict_money_status':'BLOCKED','ml_is_deployable':False,'shares_flow_data_used':False})
    print('FROZEN',len(sources),'input/code hashes')

def config():return json.loads((OUT/'CONFIG.json').read_text(encoding='utf-8'))

def check_sources():
    c=config()
    corrections=OUT/'SOURCE_CORRECTIONS.json'
    current=json.loads(corrections.read_text(encoding='utf-8'))['current_hashes'] if corrections.exists() else {}
    for path,sha in c['sources'].items():
        if digest(ROOT/path)!=current.get(path,sha):raise ValueError('Frozen source changed: '+path)
    return c

def frames():
    c=config();result={};actions={}
    for s in SYMBOLS:
        f=pd.DataFrame(json.loads((PARENT/'data-check'/(s+'-bars.json')).read_text(encoding='utf-8')))
        f=f[f.date<=c['end']].sort_values('date').set_index('date')
        a=json.loads((PARENT/'data-check'/(s+'-actions.json')).read_text(encoding='utf-8'))
        if s=='510500.XSHG':a=json.loads((ROOT/'docs/research/hj-etf-02/verified_actions.json').read_text(encoding='utf-8'))
        actions[s]=a
        factor=pd.Series(1.,index=f.index)
        for e in a:
            if e['date'] in factor.index:factor.loc[e['date']]*=float(e['qmt_dr'])
        # Ratios at decision date cancel any future scalar; only effective actions
        # enter each historical daily return. No anchored future normalization.
        f['tr']=f.close*factor.cumprod()
        r=f.tr.pct_change()
        for n in [5,20,60]:f['ret'+str(n)]=f.tr.pct_change(n)
        f['vol20']=r.rolling(20).std()*np.sqrt(252)
        for n in [10,20,60]:f['over_ma'+str(n)]=f.tr/f.tr.rolling(n).mean()-1
        f['dd60']=f.tr/f.tr.rolling(60).max()-1
        f['amount_ratio']=f.amount/f.amount.shift(1).rolling(20).mean()
        f['amount_trend']=f.amount.rolling(5).mean()/f.amount.rolling(20).mean()-1
        result[s]=f
    return result,actions

def unit_path(f,actions,entry):
    """Fractional one-unit label path, no reinvestment or future adjustment."""
    z=f.loc[entry:].copy();qty=1.;income=0.;q=[];cash=[]
    byday={a['date']:a for a in actions}
    for i,day in enumerate(z.index):
        if i and day in byday:
            a=byday[day];income+=qty*float(a.get('cash_per_share',0));qty*=float(a.get('scale_factor',1))
        q.append(qty);cash.append(income)
    z['qty']=q;z['income']=cash
    buy=float(z.iloc[0].open)+.001
    z['wealth']=(z.qty*z.close+z.income)/buy
    z['net']=(z.qty*(z.close-.001)*(1-.0003)+z.income)/(buy*(1+.0003))-1
    z['low_wealth']=(z.qty*z.low+z.income)/buy
    return z

def build():
    c=check_sources();fs,actions=frames()
    signals=pd.read_csv(PARENT/'current_signals.csv');assert len(signals)==112 and signals.event_id.is_unique
    days=json.loads((PARENT/'data-check/calendar.json').read_text(encoding='utf-8'));pos={d:i for i,d in enumerate(days)}
    entries=[];daily=[];technical=[]
    for s,f in fs.items():
        for day,r in f.iterrows():
            if '2019-01-01'<=day<=c['end'] and np.isfinite(r[BASE].to_numpy(dtype=float)).all():technical.append(dict(symbol=s,date=day,**{k:float(r[k]) for k in BASE}))
    for e in signals.itertuples():
        f=fs[e.symbol];i=pos[e.entry_date];sig=f.loc[e.signal_date]
        features={'entry_'+k:float(sig[k]) for k in BASE}
        features.update({'direction_'+str(k):float(e.symbol==s) for k,s in enumerate(SYMBOLS)})
        z=unit_path(f,actions[e.symbol],e.entry_date)
        meta={'event_id':e.event_id,'symbol':e.symbol,'signal_date':e.signal_date,'entry_date':e.entry_date,'date_group':e.signal_date,'input_quality':'diagnostic_only'}
        arow=dict(meta,**features,input_complete=bool(np.isfinite(list(features.values())).all()))
        for h in HORIZONS:
            target=i+h-1;ds=days[i:target+1];complete=target<len(days) and len(ds)==h and all(d in z.index for d in ds)
            arow['label_end_'+str(h)]=days[target] if complete else ''
            arow['y_net_'+str(h)]=float(z.loc[ds[-1],'net']) if complete else np.nan
            arow['y_mae_'+str(h)]=float(min(0,z.loc[ds,'low_wealth'].min()-1)) if complete else np.nan
        entries.append(arow)
        peak=1.;last=i
        for day,r in z.iterrows():
            t=pos[day];wealth=float(r.wealth)
            if wealth>peak:last=t
            peak=max(peak,wealth)
            state=dict(meta,decision_date=day,session=t,**features,**{k:float(r[k]) for k in BASE},age=t-i+1,
                profit=wealth-1,peak_profit=peak-1,from_peak=wealth/peak-1,nohigh=t-last,
                risk_stop=wealth<=.92,rule_nohigh=t-last>=10,rule_trail=wealth<=peak*.95)
            # Baseline for continuation is SELL next open; outcome uses only
            # distributions newly earned after that next open, not past income.
            for h in [5,10]:
                end=t+h;seq=days[t+1:end+1]
                complete=end<len(days) and len(seq)==h and all(d in z.index for d in seq)
                state['label_end_'+str(h)]=days[end] if complete else ''
                if complete:
                    first=z.loc[seq[0]];lastrow=z.loc[seq[-1]];base=float(first.qty*first.open)
                    future=float(lastrow.qty*(lastrow.close-.001)+lastrow.income-first.income)
                    ret=future/(base+.001*float(first.qty))-1-.0006
                    low=(z.loc[seq,'qty']*z.loc[seq,'low']+z.loc[seq,'income']-first.income).min()/base-1
                    state['y_up_'+str(h)]=float(ret>0);state['y_return_'+str(h)]=ret
                    if h==10:state['y_down_10']=float(low<=-.05)
                else:
                    state['y_up_'+str(h)]=np.nan;state['y_return_'+str(h)]=np.nan
                    if h==10:state['y_down_10']=np.nan
            daily.append(state)
    a=pd.DataFrame(entries);b=pd.DataFrame(daily)
    a['label_end']=a[[f'label_end_{h}' for h in HORIZONS]].max(axis=1)
    # A uses only events with ALL five labels observed; incomplete longest
    # labels cannot silently become shorter-horizon training rows.
    a['all_labels']=a[[f'y_net_{h}' for h in HORIZONS]].notna().all(axis=1)
    a.to_csv(OUT/'training_entries.csv',index=False);b.to_csv(OUT/'training_states.csv.gz',index=False,compression='gzip')
    pd.DataFrame(technical).to_csv(OUT/'technical_features.csv.gz',index=False,compression='gzip')
    dictionary={k:{'role':'input','available':'signal close for ML-A; decision close for ML-B','future_data':False} for k in DYNAMIC}
    dictionary.update({k:{'role':'label_only','future_data':True,'never_model_input':True} for k in a.columns if k.startswith('y_') or k.startswith('label_end')})
    dictionary['label_B']='y_up_5/10, y_return_5/10 and y_down_10 are future LABELS only; label_end = last required future session'
    dictionary['weights']='inverse event row count, then inverse same-decision-date multiplicity, normalized; reduces correlated weighting, not independent evidence'
    write(OUT/'DATA_DICTIONARY.json',dictionary)
    write(OUT/'dataset_summary.json',{'events':len(a),'states':len(b),'entry_dates':a.date_group.nunique(),'events_all_A_labels':int(a.all_labels.sum()),'A_features':STATIC,'B_features':DYNAMIC,'scope':'diagnostic_only'})
    print('DATA',len(a),len(b))

def weights(df,dynamic=False):
    w=np.ones(len(df))
    if dynamic:
        w/=df.groupby('event_id').event_id.transform('size').to_numpy()
        w/=df.groupby('decision_date').event_id.transform('size').to_numpy()
    else:w/=df.groupby('date_group').event_id.transform('size').to_numpy()
    return w*len(w)/w.sum()

def fit_model(df,cols,target,kind):
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import Ridge,LogisticRegression
    scaler=StandardScaler().fit(df[cols]);x=scaler.transform(df[cols]);y=df[target].to_numpy();w=weights(df,'decision_date' in df)
    if kind=='logistic' and len(np.unique(y))<2:
        return {'features':cols,'mean':scaler.mean_.tolist(),'scale':scaler.scale_.tolist(),'coef':[0.]*len(cols),'intercept':0.,'kind':'constant','constant':float(np.average(y,weights=w))}
    model=Ridge(alpha=10.) if kind=='ridge' else LogisticRegression(C=.1,max_iter=2000,random_state=20261016)
    model.fit(x,y,sample_weight=w)
    return {'features':cols,'mean':scaler.mean_.tolist(),'scale':scaler.scale_.tolist(),'coef':np.ravel(model.coef_).tolist(),'intercept':float(np.ravel(model.intercept_)[0]),'kind':kind}

def predict(model,frame):
    if model['kind']=='constant':return np.full(len(frame),model['constant'])
    x=(frame[model['features']].to_numpy(dtype=float)-np.array(model['mean']))/np.array(model['scale'])
    value=x@np.array(model['coef'])+model['intercept']
    return 1/(1+np.exp(-np.clip(value,-40,40))) if model['kind']=='logistic' else value

def cutoff_for(year,days,embargo):
    boundary=next(i for i,d in enumerate(days) if d>=f'{year}-01-01')
    return days[max(0,boundary-embargo)]

def train_subset(df,cutoff,year,A=False):
    mask=(df.entry_date<f'{year}-01-01')&(df.label_end<cutoff)&(df.label_end!='')
    if A:mask &=df.all_labels & df.input_complete
    return df[mask].copy()

def fit_pair(a,b,c):
    result={'A':{},'B':{}}
    sufficient=a.event_id.nunique()>=c['min_training_events'] and a.date_group.nunique()>=c['min_training_dates']
    if sufficient:
        for h in HORIZONS:
            a=a.copy();a['win']=(a[f'y_net_{h}']>0).astype(int)
            result['A'][str(h)]={'return':fit_model(a,STATIC,f'y_net_{h}','ridge'),'mae':fit_model(a,STATIC,f'y_mae_{h}','ridge'),'win':fit_model(a,STATIC,'win','logistic')}
    sufficient=b.event_id.nunique()>=c['min_training_events'] and b.date_group.nunique()>=c['min_training_dates']
    if sufficient:
        for target in ['y_up_5','y_up_10','y_down_10']:result['B'][target]=fit_model(b,DYNAMIC,target,'logistic')
    return result

def predict_A(models,a,c):
    records=[]
    for r in a.itertuples():
        f=pd.DataFrame([r._asdict()]);options=[]
        usable=bool(r.input_complete) and str(r.input_complete)!='False'
        for h,m in (models.items() if usable else []):
            pred=float(predict(m['return'],f)[0]);mae=min(0.,float(predict(m['mae'],f)[0]));win=float(predict(m['win'],f)[0])
            ok=win>=c['risk']['min_predicted_win'] and -mae<=c['risk']['max_predicted_mae']
            options.append({'horizon':int(h),'pred_net':pred,'pred_mae':mae,'pred_win':win,'eligible':ok})
        eligible=[o for o in options if o['eligible']]
        # Equal expected total return alone rewards longer occupation. Per-day
        # risk-adjusted score is fixed before evaluation, not calibrated on tests.
        selected=max(eligible,key=lambda o:(o['pred_net']+o['pred_mae']*.5)/o['horizon'])['horizon'] if eligible else c['fallback_A_horizon']
        records.append({'event_id':r.event_id,'symbol':r.symbol,'entry_date':r.entry_date,'selected_horizon':selected,'fallback':not bool(eligible),'options':json.dumps(options)})
    return records

def rolling():
    c=check_sources();a=pd.read_csv(OUT/'training_entries.csv',keep_default_na=False)
    for k in a.columns:
        if k.startswith('y_'):a[k]=pd.to_numeric(a[k],errors='coerce')
    b=pd.read_csv(OUT/'training_states.csv.gz',keep_default_na=False,low_memory=False)
    for k in b.columns:
        if k.startswith('y_') or k in DYNAMIC:b[k]=pd.to_numeric(b[k],errors='coerce')
    b['label_end']=b.label_end_10;b=b.replace([np.inf,-np.inf],np.nan)
    days=json.loads((PARENT/'data-check/calendar.json').read_text(encoding='utf-8'))
    allpred=[];daily=[];folds=[];importance=[];members=[];validation=[]
    for year in c['test_entry_years']:
        cutoff=cutoff_for(year,days,c['embargo_sessions'])
        atr=train_subset(a,cutoff,year,True);btr=train_subset(b,cutoff,year).dropna(subset=DYNAMIC+['y_up_5','y_up_10','y_down_10'])
        # An event may appear only on one side of the ENTRY-year partition.
        ate=a[a.entry_date.str[:4]==str(year)];bte=b[b.entry_date.str[:4]==str(year)].copy()
        assert not set(atr.event_id)&set(ate.event_id) and not set(btr.event_id)&set(bte.event_id)
        assert (atr.label_end<cutoff).all() and (btr.label_end<cutoff).all()
        models=fit_pair(atr,btr,c);write(OUT/'models'/f'{year}.json',models)
        for name,df in [('A',atr),('B',btr)]:
            for _,r in df.iterrows():members.append({'fold':year,'model':name,'event_id':r.event_id,'feature_date':r.get('decision_date',r.signal_date),'label_end':r.label_end,'cutoff':cutoff})
        for group,groupmodels in models.items():
            flat={f'{h}_{task}':m for h,v in groupmodels.items() for task,m in v.items()} if group=='A' else groupmodels
            for task,m in flat.items():
                importance += [{'fold':year,'model':group,'target':task,'feature':k,'standardized_coef':v} for k,v in zip(m['features'],m['coef'])]
        p=predict_A(models['A'],ate,c)
        for r in p:r['fold']=year
        allpred+=p
        for target,m in models['B'].items():bte['p_'+target]=predict(m,bte)
        bte['fold']=year;bte['B_model_available']=bool(models['B'])
        daily.append(bte)
        folds.append({'fold':year,'cutoff':cutoff,'train_A_events':len(atr),'train_B_events':btr.event_id.nunique(),'train_B_rows':len(btr),'test_events':len(ate),'test_states':len(bte),'max_A_label':atr.label_end.max() if len(atr) else '', 'max_B_label':btr.label_end.max() if len(btr) else '', 'A_available':bool(models['A']),'B_available':bool(models['B'])})
        # Honest inner validation: previous entry-year, trained at its own Jan1.
        # Only validation outcomes already complete before outer cutoff count.
        iy=year-1;ic=cutoff_for(iy,days,c['embargo_sessions'])
        ia=train_subset(a,ic,iy,True);ib=train_subset(b,ic,iy).dropna(subset=DYNAMIC+['y_up_5','y_up_10','y_down_10'])
        inner=fit_pair(ia,ib,c);va=a[(a.entry_date.str[:4]==str(iy)) & a.all_labels & (a.label_end<cutoff)]
        vp=predict_A(inner['A'],va,c)
        vals=[]
        for r in vp:
            event=va[va.event_id==r['event_id']].iloc[0];ret=float(event['y_net_'+str(r['selected_horizon'])]);vals.append(ret)
            validation.append({'outer_fold':year,'model':'A','event_id':r['event_id'],'return':ret,'horizon':r['selected_horizon'],'fallback':r['fallback'],'inner_cutoff':ic,'label_end':event['label_end_'+str(r['selected_horizon'])]})
        # B validation measures probabilities, not a fabricated fund portfolio.
        vb=b[(b.entry_date.str[:4]==str(iy))&(b.label_end<cutoff)&(b.label_end!='')].dropna(subset=DYNAMIC+['y_up_5','y_up_10','y_down_10'])
        if inner['B'] and len(vb):
            for target,m in inner['B'].items():
                pp=predict(m,vb);yy=vb[target].to_numpy();validation.append({'outer_fold':year,'model':'B','target':target,'n':len(vb),'brier':float(np.average((pp-yy)**2,weights=weights(vb,True))),'inner_cutoff':ic,'label_end':vb.label_end.max()})
        folds[-1]['validation_A_n']=len(vals);folds[-1]['validation_A_win']=sum(v>0 for v in vals)/len(vals) if vals else None
        folds[-1]['validation_win_floor_pass']=bool(vals and folds[-1]['validation_A_win']>=c['risk']['validation_win_floor'])
        folds[-1]['validation_portfolio_drawdown_status']='NOT_CERTIFIED; no substitution of label MAE for portfolio drawdown'
        print('FOLD',year,len(atr),len(btr),len(ate),flush=True)
    pd.DataFrame(allpred).to_csv(OUT/'predictions_A.csv',index=False)
    pd.concat(daily,ignore_index=True).to_csv(OUT/'predictions_B.csv.gz',index=False,compression='gzip')
    pd.DataFrame(folds).to_csv(OUT/'rolling_folds.csv',index=False)
    pd.DataFrame(importance).to_csv(OUT/'feature_importance.csv',index=False)
    pd.DataFrame(members).to_csv(OUT/'training_membership.csv.gz',index=False,compression='gzip')
    pd.DataFrame(validation).to_csv(OUT/'validation.csv',index=False)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','build','rolling']);args=p.parse_args()
    {'freeze':freeze,'build':build,'rolling':rolling}[args.action]()
