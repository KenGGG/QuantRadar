"""Compare paired audited native plain and rights books on identical inputs."""
from pathlib import Path
import argparse,hashlib,json
import numpy as np
import pandas as pd
base=Path(__file__).resolve().parent
parser=argparse.ArgumentParser()
parser.add_argument('--plain',default='native-label-stable-v1')
parser.add_argument('--rights',default='native-label-stable-rights-v1')
args=parser.parse_args()
plain,right=(base/name for name in (args.plain,args.rights))
def read(path):
    return json.loads(path.read_bytes())
def verify(run):
    done=read(run/'DONE.json')
    assert not done['network_fallback']
    for name,expected in done['files'].items():
        assert hashlib.sha256((run/name).read_bytes()).hexdigest()==expected,(run.name,name)
    request=read(run/'request.json')
    audit=read(run/'INDEPENDENT_AUDIT.json')
    assert audit['arithmetic_and_causality_passed']
    assert audit['days']==done['daily_records']==2808
    assert audit['decisions']==done['decisions']==562
    assert audit['max_NAV_error_cny']<.02 and audit['max_cash_error_cny']<.02
    return request,audit
pr,pa=verify(plain)
rr,ra=verify(right)
for field in ('start','end','initial_cash','execution','factor_files','models','panel','prepared','snapshot_sha256'):
    assert pr[field]==rr[field],field
assert 'rights_policy' not in pr and 'rights_policy' in rr
assert not ra['held_rights_issues_not_modeled_by_native_event_adapter']
p=pd.read_csv(plain/'daily_records.csv').set_index('date')
r=pd.read_csv(right/'daily_records.csv').set_index('date')
p.index=p.index.str[:10];r.index=r.index.str[:10]
assert p.index.equals(r.index) and p.index.is_unique
np.testing.assert_array_equal(p.benchmark_value,r.benchmark_value)
rights=read(right/'rights.json')
assert ra['independent_rights_lifecycle_checks']==len(rights['events'])+len(rights['pending_marks'])
screen=read(base/('RIGHTS_SCREEN_'+right.name+'.json'))
expected=[e for e in screen['known_announcements'] if e['in_existing_adapter']]
for e in expected:
    by_action={x['event']:x for x in rights['events'] if x['symbol']==e['symbol']}
    assert set(by_action)=={'subscribe','list'}
    assert e['fractional_numerator']==0
    assert by_action['subscribe']=={'event':'subscribe','date':e['payment_date'],'symbol':e['symbol'],
                                   'shares':e['subscription_shares'],'cash':-e['subscription_cash']}
    assert by_action['list']=={'event':'list','date':e['listing_date'],'symbol':e['symbol'],
                              'shares':e['subscription_shares'],'cash':0.}
assert len(rights['events'])==2*len(expected)
first=min(e['payment_date'] for e in expected if e['subscription_shares']>0)
np.testing.assert_array_equal(p.loc[p.index<first,'total_value'],r.loc[r.index<first,'total_value'])
d=r.total_value-p.total_value
def metrics(daily,audit):
    nav=daily.total_value/pr['initial_cash']
    return {'ending_cny':float(daily.total_value.iloc[-1]),'cumulative_pct':100*float(nav.iloc[-1]-1),
            'max_drawdown_pct':100*float((nav/nav.cummax()-1).min()),'fills':audit['fills'],
            'days':audit['days'],'decisions':audit['decisions'],'max_cash_error_cny':audit['max_cash_error_cny'],
            'max_nav_error_cny':audit['max_NAV_error_cny']}
out={'plain':metrics(p,pa),'rights':metrics(r,ra),'first_subscription':first,
     'terminal_equity_difference_cny':float(d.iloc[-1]),'max_absolute_daily_equity_difference_cny':float(d.abs().max()),
     'max_absolute_daily_equity_difference_date':d.abs().idxmax(),'days_different_beyond_one_cent':int((d.abs()>.01).sum()),
     'configured_events':rights['events'],'pending_mark_checks':len(rights['pending_marks']),
     'paired_runs_have_identical_factor_inputs':True,'qualification':'Conditional full-subscription native next-open diagnostic.'}
(base/('RIGHTS_COMPARISON_'+right.name+'.json')).write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out,indent=2))
