from test_multi_etf_exit_research import sample
from quantradar2.etf_exit_research import simulate,audit


def test_close_peak_triggers_next_open_at_gap_price():
    days,f=sample([100,120,110,85],[100,101,119,80])
    s,d,fills,trades,events=simulate(f,[],[days[0]],days,days[0],days[-1],'trailclose_0.05',stop=None)
    audit(d,fills,events)
    assert trades[0]['reason']=='close_price_trailing'
    assert trades[0]['exit_date']==days[3]
    assert fills.iloc[1].price==80


def test_entry_open_is_not_used_as_highest_close():
    days,f=sample([90,91,92],[100,91,92])
    s,d,fills,trades,events=simulate(f,[],[days[0]],days,days[0],days[-1],'trailclose_0.05',stop=None)
    assert len(fills)==1 and trades==[]


def test_high_intraday_price_does_not_trigger_close_rule():
    days,f=sample([100,102,103],[100,120,103])
    s,d,fills,trades,events=simulate(f,[],[days[0]],days,days[0],days[-1],'trailclose_0.05',stop=None)
    assert len(fills)==1 and trades==[]


def test_effective_split_rescales_peak_without_false_exit():
    days,f=sample([100,120,60,61])
    action=dict(date=days[2],qmt_dr=2.,scale_factor=2.,cash_per_share=0)
    s,d,fills,trades,events=simulate(f,[action],[days[0]],days,days[0],days[-1],'trailclose_0.05',stop=None)
    audit(d,fills,events)
    assert len(fills)==1 and trades==[]
