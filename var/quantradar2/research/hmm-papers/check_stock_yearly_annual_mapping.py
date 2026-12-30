from pathlib import Path
import json
base=Path(__file__).resolve().parent
pairs=[
('V2_BENCHMARK_WINS','V2_YEARLY_ANNUAL',20),
('WITH_INDUSTRY_BENCHMARK_WINS','WITH_INDUSTRY_YEARLY_ANNUAL',30),
('JUNE2007_PROXY_BENCHMARK_WINS','JUNE2007_PROXY_YEARLY_ANNUAL',30),
('LABEL_STABLE_BENCHMARK_WINS','LABEL_STABLE_YEARLY_ANNUAL',20),
('LABEL_STABLE_JUNE2007_PROXY_BENCHMARK_WINS','LABEL_STABLE_JUNE2007_PROXY_YEARLY_ANNUAL',30),
('LABEL_STABLE_JUNE2007_RAW_RANK','LABEL_STABLE_JUNE2007_RAW_RANK_YEARLY_ANNUAL',30),
]
results=[]
for old,new,count in pairs:
    def read(n):
        file=base/('PAPER1_COMPARISON_'+n+'.json')
        return {r['id']:r for r in json.loads(file.read_bytes())['targets']}
    a,b=read(old),read(new)
    assert a.keys()==b.keys()
    changed=[k for k in a if a[k]!=b[k]]
    annual=[k for k in changed if b[k]['metric']=='annual_pct']
    assert len(annual)==count
    for k in annual:
        row=b[k]
        assert row['table'] in ('table2','table4','table6') and '2008'<=row['row']<='2017'
        fields=('diagnostic_local_value','diagnostic_total_cap_value') if row['table']=='table6' else ('local_value',)
        ret=b[k.replace('annual_pct','return_pct')]
        assert all(row[f]==ret[f] for f in fields)
    others=set(changed)-set(annual)
    assert not others or old.endswith('RAW_RANK') and len(others)==3 and all(b[k]['row']=='中证500' and b[k]['metric']=='win_pct' for k in others)
    comparable=[r for r in b.values() if r['metric'].endswith('_pct') and r['status'] in ('different','matched_display_precision')]
    results.append({'output':'PAPER1_COMPARISON_'+new+'.json','changed_full_year_annual_rows':len(annual),
         'other_changes':sorted(others),'comparable_pct':len(comparable),'within_half_pp':sum(abs(r['difference_display_units'])<=.5 for r in comparable)})
(base/'STOCK_YEARLY_ANNUAL_MAPPING_AUDIT.json').write_text(json.dumps(results,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
print(json.dumps(results,indent=2))
