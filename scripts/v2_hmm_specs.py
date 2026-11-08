"""Freeze displayed targets after visual review of the supplied PDF pages."""
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'var/quantradar2/research/hmm-papers'
DOCS = ROOT / 'docs/research/hmm-papers'


def main():
    text = (BASE / 'paper1.txt').read_text(encoding='utf-8')
    pages = {int(n): body for n, body in re.findall(r'--- PAGE (\d+) ---\n(.*?)(?=\n--- PAGE|\Z)', text, re.S)}
    targets = []

    def row(paper, table, page, name, keys, values, future=False, decimals=2):
        assert len(keys) == len(values), (table, name, keys, values)
        for key, value in zip(keys, values):
            targets.append({'id': f'p{paper}.{table}.{name}.{key}', 'paper': paper,
                'table': table, 'pdf_page': page, 'row': name, 'metric': key,
                'displayed_value': value, 'tolerance_display_units': 0.5*10**(-decimals),
                'uses_future_state_set': future, 'status': 'pending',
                'units': 'as displayed; percentages are percentage points, ratios unscaled'})

    six = ['return_pct', 'annual_pct', 'volatility_pct', 'information_ratio', 'drawdown_pct', 'win_pct']
    for table, page, keys in [('table1',18,six),('table3',20,six+['turnover_pct']),('table5',21,six+['turnover_pct'])]:
        body = pages[page].split('表'+table[5:]+'：',1)[1].split('数据来源',1)[0]
        matches = re.findall(r'^(多空|多头|指数对冲|中证\s*500)\s+([^\n]+)$',body,re.M)
        assert len(matches)==3, (table,matches)
        for name, line in matches:
            values = [float(v) for v in re.findall(r'-?\d+\.\d+',line)]
            row(1,table,page,re.sub(r'\s+','',name),keys[:len(values)],values)
    for table,page in [('table2',19),('table4',20),('table6',22)]:
        body = pages[page].split('表'+table[5:]+'：',1)[1].split('数据来源',1)[0]
        matches=re.findall(r'^(20\d\d)\s+([^\n]+)$',body,re.M)
        assert len(matches)==12
        for year,line in matches:
            values=[float(v) for v in re.findall(r'-?\d+\.\d+',line)]
            row(1,table,page,year,six,values)
    keys=six+['turnover_pct']
    for name,values in [('long_short',[9202.96,48.68,16.93,2.88,-15.74,66.96,50.12]),
                        ('index_hedge',[401.46,14.82,8.33,1.78,-19.94,59.11,32.88]),
                        ('industry_neutral',[455.40,16.19,7.57,2.14,-9.69,63.39,31.48])]:
        row(1,'table7',23,name,keys,values)
    row(1,'section4.2.1',16,'IC',['mean','std'],[.082,.135],decimals=3)
    for i,v in enumerate([2290,927,937,629,312,232,128,37,-33,-81],1):
        row(1,'figure12',18,str(i),['return_pct'],[v],decimals=0)
    scores={'ATR14':26.3,'efficiency20':16.6,'return1':15.8,'MACD':13.8,'AR':12.9,'MFI':7.3,
            'BR':6.9,'MA5_MA20':6.2,'amplitude':5.6,'ROC':2.6,'CCI':.7,'close_MA20':-.9,
            'BIAS':-2.,'close_MA5':-2.1,'RSI':-2.9,'PVT':-6.1,'efficiency5':-7.,'OBV':-7.3}
    for k,v in scores.items():row(2,'table1',5,k,['score'],[v],decimals=1)
    metrics=['win_pct','opens','closes','return_pct','annual_pct','drawdown_pct','sharpe','cost_cny','return_drawdown']
    single={
        'ATR14':([71.63,4.3,3.4,47.03,15.04,12.76,1.40,1396,3.82],[50,5,4,73.45,23.48,15.26,1.38,1853,4.81],3),
        'efficiency20':([55.03,68.5,67.5,59.79,19.12,22.95,1.34,26163,2.81],[59.65,58,57,92.34,29.52,24.05,1.32,25651,3.84],4),
        'return1':([51.05,18.2,17.5,47.97,15.34,26.86,1.10,7072,2.31],[53.33,16,15,97.20,31.07,19.53,1.38,7139,4.98],6),
        'MACD':([51.74,28.7,28.7,35.19,11.25,16.95,.83,8679,2.34],[55.56,18,18,67.83,21.68,21.92,1.41,6539,3.09],5),
        'AR':([51.58,31,31,37.01,11.90,22.68,1.24,10529,1.64],[48.48,33,33,49.10,15.70,23.14,1.29,11789,2.12],9),
        'MFI':([44.54,32.3,32.3,18.96,6.09,21.39,.95,9814,.86],[56.52,23,23,42.96,13.73,22.29,1.24,7904,1.93],4)}
    for name,(avg,best,state) in single.items():
        row(2,'table2',5,name+'.average',metrics,avg)
        row(2,'table2',5,name+'.parentheses_best_return',metrics,best)
        row(2,'table2',5,name,['star_state_count'],[state],decimals=0)
    for name,values,future in [
        ('dynamic_3_to_4',[66.67,13,12,101.87,32.57,12.29,1.32,5596,8.29],False),
        ('static_3',[55.56,10,9,65.53,20.95,12.27,1.42,3906,5.34],False),
        ('static_4_oracle',[69.23,14,13,105.14,33.61,12.30,1.32,6063,8.55],True)]:
        row(2,'table3',6,name,metrics,values,future=future)
    row(2,'table4',7,'static_2',metrics,[58,50,50,103.42,10.27,12.23,1.81,22847,8.46])
    row(2,'table4',7,'static_3_oracle',metrics,[54.29,36,35,236.63,23.49,12.23,1.41,24043,19.35],future=True)
    stats={
        'HMM':[[56.82,13.3,12.8,44.88,14.35,14.95,1.37,4558,3.37],[100,26,26,83.69,26.76,24.37,1.44,8973,5.48],[34.62,2,1,3.24,1.04,6.98,1.26,483,.32],[17.70,7.2,7.5,20.33,6.50,5.79,.06,2462,1.71]],
        'MA':[[47.53,15.6,15.5,45.33,15.13,31.52,.49,5428,1.65],[61.54,44,44,71.12,23.73,46.60,.78,13902,3.32],[33.33,6,5,10.85,3.62,20.26,.13,1990,.27],[8.37,11.2,11.3,18.94,6.32,8.07,.20,3452,.95]],
        'kmeans':[[40.11,34.1,34,28.39,9.47,17.96,.60,11062,1.82],[53.06,80,80,45.54,15.19,35.99,1.08,23056,3.43],[31.03,20,20,-1.32,-.44,13.29,-.02,7065,-.04],[7.15,16.2,16.2,11.49,3.83,5.90,.27,4451,.90]]}
    for name,values in stats.items():
        for stat,v in zip(['Avg','Max','Min','SD'],values):row(2,'table5',8,name+'.'+stat,metrics,v)
    # Respect each table's printed precision; counts/costs printed as integers.
    for t in targets:
        if t['paper']==2 and t['metric'] in ['cost_cny']:
            t['tolerance_display_units']=.5
        if t['paper']==2 and t['metric'] in ['opens','closes']:
            t['tolerance_display_units']=.05 if t['table'] in ['table2','table5'] else 0
        if t['metric']=='star_state_count':t['tolerance_display_units']=0
    assert len({t['id'] for t in targets})==len(targets)
    output={'schema':1,'source_manifest':'sources.json','targets':targets,
            'counts':{str(p):sum(t['paper']==p for t in targets) for p in [1,2]},
            'curve_policy':'Reproduce all financial curves and factor/state diagnostics; no pixel parity or invented digitized time series.',
            'reviewed_pdf_pages':{'1':[13,14,15,16,18,19,20,21,22,23],'2':[3,4,5,6,7,8]},
            'source_inconsistencies':[
                'P1 p14 lower clipping boundary prose says mean minus 3std, printed shorthand repeats plus: use prose mean minus.',
                'P1 CSI500 volatility differs in table1 (33.64) and table3/5 (23.79); retain both targets.',
                'P1 p15 figure starts 2007-01-15 but ten training periods plus length10 require history before index inception. Training-pool warmup convention unresolved.',
                'P2 equation10 combines forall/exists with same indexed return; literal expression and low-volatility prose do not uniquely specify implementation.',
                'P2 table5 columnwise extrema are not one winning account; e.g. MA best annual return and max drawdown come from different rows.',
                'P2 returns labeled annual do not match standard compound annualization; preserve published label and calculate standard CAGR separately.'
            ]}
    DOCS.mkdir(parents=True,exist_ok=True)
    (DOCS/'targets.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'targets':len(targets),'by_paper':output['counts']}))


if __name__=='__main__':main()
