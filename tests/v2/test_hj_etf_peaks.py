import importlib.util
from pathlib import Path
import pandas as pd
import pytest

spec = importlib.util.spec_from_file_location('peaks', Path(__file__).resolve().parents[2]/'scripts/v2_hj_etf_peaks.py')
peaks = importlib.util.module_from_spec(spec);spec.loader.exec_module(peaks)


def frame(bars):
    return pd.DataFrame([dict(date=f'2026-01-{i+1:02}',open=o,high=h,low=l,close=c)
                         for i,(o,h,l,c) in enumerate(bars)])


def test_high_on_buy_day_is_not_sellable_and_entry_stop_defers_t1():
    x=frame([(100,130,90,95),(96,110,94,100),(101,120,100,110)])
    r=peaks.excursion(x,0)
    assert r['entry_day_breach_unsellable_t1']
    assert r['stop_model_price']==96
    assert r['peak_before_stop_upper_price']==96
    assert r['unlimited_peak_price']==120


def test_gap_below_barrier_exits_at_open_not_fictional_minus8():
    r=peaks.excursion(frame([(100,105,95,101),(85,140,80,130)]),0)
    assert r['stop_model_price']==85
    assert r['peak_before_stop_upper_price']==85
    assert r['stop_model_return']==pytest.approx(-.15)


def test_intraday_order_ambiguity_is_a_range():
    r=peaks.excursion(frame([(100,105,95,101),(99,110,90,95)]),0)
    assert r['peak_before_stop_lower_price']==99
    assert r['peak_before_stop_upper_price']==110
    assert r['daily_high_low_order_ambiguous']
    assert r['stop_model_price']==92


def test_unlimited_future_peak_does_not_leak_into_pre_stop_peak():
    r=peaks.excursion(frame([(100,110,95,101),(101,115,100,110),(90,99,85,95),(100,200,99,180)]),0)
    assert r['peak_before_stop_upper_price']==115
    assert r['unlimited_peak_price']==200


def test_no_stop_is_open_and_can_have_negative_sellable_peak():
    r=peaks.excursion(frame([(100,120,95,100),(95,98,93,97)]),0)
    assert r['status']=='open_at_sample_end'
    assert r['stop_model_return'] is None
    assert r['peak_before_stop_upper_return']==pytest.approx(-.02)
