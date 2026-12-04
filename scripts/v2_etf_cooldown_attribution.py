"""Evidence-based phase-one attribution; no counterfactual profits claimed."""
import json
import pandas as pd
from v2_etf_cooldown_research import OUT,POOL,ROOT,digest

def run():
    signals=pd.read_csv(OUT/'signals.csv'); rows=[]; first=[]
    for symbol in POOL:
        ledgers={c:pd.read_csv(OUT/f'c{c}-cost1'/symbol/'closed_trades.csv') for c in [0,60]}
        accepted=set(signals[(signals.symbol==symbol)&(signals.cooldown==60)&signals.accepted].entry_date.dropna())
        for c,ledger in ledgers.items():
            for trade in ledger.to_dict('records'):
                other=ledgers[60 if c==0 else 0]
                common=trade['entry_date'] in set(other.entry_date)
                reason='common_entry' if common else ('cooldown_rejected' if c==0 and trade['entry_date'] not in accepted else 'account_path_difference')
                rows.append(dict(symbol=symbol,cooldown=c,classification=reason,**trade))
        daily={c:pd.read_csv(OUT/f'c{c}-cost1'/symbol/'daily.csv') for c in [0,60]}
        a,b=daily[0],daily[60]
        different=(a.total_value-b.total_value).abs()>1e-5
        i=int(different.to_numpy().argmax()) if different.any() else None
        first.append(dict(symbol=symbol,first_nav_divergence=a.date.iloc[i] if i is not None else None,nav0=float(a.total_value.iloc[i]) if i is not None else None,nav60=float(b.total_value.iloc[i]) if i is not None else None))
    trades=pd.DataFrame(rows);trades.to_csv(OUT/'trade-attribution.csv',index=False)
    trades.groupby(['cooldown','classification']).agg(count=('net_profit','size'),profit=('net_profit','sum'),loss_count=('net_profit',lambda x:int((x<0).sum())),loss_sum=('net_profit',lambda x:float(x[x<0].sum()))).to_csv(OUT/'attribution-summary.csv')
    (OUT/'first-nav-divergence.json').write_text(json.dumps(first,indent=2),encoding='utf-8')
    sources=[ROOT/'scripts/v2_etf_cooldown_research.py',ROOT/'scripts/v2_etf_cooldown_native.py',ROOT/'scripts/v2_etf_cooldown_attribution.py',ROOT/'backend/quantradar2/etf_exit_research.py']
    sources+=list((ROOT/'docs/research/hj-seven-holding-study/data-check').glob('*.json'))
    (OUT/'SOURCE_MANIFEST.json').write_text(json.dumps({str(p.relative_to(ROOT)):digest(p) for p in sources},indent=2),encoding='utf-8')
    print(trades.groupby(['cooldown','classification']).net_profit.agg(['count','sum']).to_string())

if __name__=='__main__':run()
