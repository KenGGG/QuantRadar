"""Static descriptive figures; hindsight alignment is never a live signal."""
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from v2_hj_exit_discovery import OUT


def plot():
    import numpy as np
    import pandas as pd
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter
    detail=pd.read_csv(OUT/'event_details.csv')
    fig,ax=plt.subplots(figsize=(9,5),constrained_layout=True)
    for col,name in [('stop_lower_elapsed_official_sessions','Before original -8% stop'),('unlimited_elapsed_official_sessions','No stop, entire observed future')]:
        x=np.sort(detail[col].to_numpy());ax.step(x,np.arange(1,len(x)+1)/len(x),where='post',label=name)
    ax.set_xlabel('Official trading-session intervals from entry (entry=0)');ax.set_ylabel('Fraction of 170 events')
    ax.yaxis.set_major_formatter(PercentFormatter(1));ax.grid(alpha=.2);ax.legend();ax.set_title('Hindsight time to observed peak; right-censored snapshot')
    fig.savefig(OUT/'time_to_peak.png',dpi=160);plt.close(fig)
    aligned=pd.read_csv(OUT/'peak_feature_medians.csv').set_index('offset')
    fig,axes=plt.subplots(3,1,figsize=(10,8),sharex=True,constrained_layout=True)
    for ax,col,label in zip(axes,['amount_ratio20','close_over_ma20','past5_return'],['Money / prior 20-day mean','Close relative to 20-day MA','Trailing 5-day price return']):
        ax.plot(aligned.index,aligned[col]);ax.axvline(0,color='gray',linestyle='--');ax.grid(alpha=.2);ax.set_ylabel(label)
        if col!='amount_ratio20':ax.yaxis.set_major_formatter(PercentFormatter(1))
    axes[-1].set_xlabel('Official sessions relative to hindsight peak; positive offsets are future')
    fig.suptitle('Descriptive medians, 27 unique asset/peak pairs; raw prices, unqualified actions')
    fig.savefig(OUT/'peak_features.png',dpi=160);plt.close(fig)
    selected=aligned.loc[aligned.index.isin([-20,-10,-5,-1,0,1,5,10,20])]
    selected.to_csv(OUT/'peak_feature_selected_offsets.csv')
    s=json.loads((OUT/'path_verification.json').read_text(encoding='utf-8'))
    s['unique_unlimited_peak_dates']=detail.unlimited_peak_date.nunique()
    s['nonpositive_unlimited_potential']=int((detail.unlimited_peak_return<=0).sum())
    s['unlimited_median_return']=float(detail.unlimited_peak_return.median())
    s['unlimited_median_elapsed_sessions']=float(detail.unlimited_elapsed_official_sessions.median())
    (OUT/'path_verification.json').write_text(json.dumps(s,indent=2),encoding='utf-8')
    print(selected.to_string())


if __name__=='__main__':plot()
