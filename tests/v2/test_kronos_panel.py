import pandas as pd
import pytest
from quantradar2.kronos_panel import adjust_stock,eligible_endpoints


def test_local_cash_and_bonus_split_matches_fixed_reference_and_does_not_use_future_events():
    raw=pd.DataFrame(dict(date=['2022-01-03','2022-01-04','2022-01-05'],
        open=[100.,45.,46.],high=[101.,46.,47.],low=[99.,44.,45.],close=[100.,45.,46.],
        volume=[100.,200.,300.],amount=[10000.,9000.,13800.]))
    event=dict(date='2022-01-04',interest=10.,stock_bonus=1.,stock_gift=0.,allot_num=0.,allot_price=0.,gugai=0.,adjust_factor=999.)
    future=dict(event,date='2023-01-04',interest=99.)
    result,facts=adjust_stock(raw,[event,future],'2022-01-03','2022-01-05','2022-01-05')
    assert result.close.tolist()==[45.,45.,46.]
    assert result.volume.iloc[0]==22222
    assert result.factor.iloc[0]==pytest.approx(.45)
    assert len(facts)==1 and facts[0]['previous_close_date']=='2022-01-03'


def test_membership_endpoint_does_not_admit_later_entrants():
    frame=pd.DataFrame({'date':pd.bdate_range('2021-01-01',periods=300).strftime('%Y-%m-%d')})
    ends=eligible_endpoints(frame,[('2022-01-01','2022-12-31')])
    assert ends and min(ends)>255
    assert all(frame.date.iloc[i]>='2022-01-01' for i in ends)
