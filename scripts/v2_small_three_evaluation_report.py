"""Assemble verified native scenarios into the QuantRadar study artifact."""
import csv,hashlib,json,sys,zipfile
from pathlib import Path
import numpy as np
import pandas as pd
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'backend'))
from quantradar2.small_three_evaluation import STUDY_ROOT,BASE_ROOT,REFERENCE_ROOT,REFERENCE_RUN,CASES,FUNDS,attribution
from quantradar2.dynamic_prepared import dump,sha
from quantradar2.evaluation_policy_audit import audit_policy

def read(p):return json.loads(p.read_text(encoding='utf-8'))
def main():
    plan=read(STUDY_ROOT/'plan.json');summaries=[];curves=[];years=[];frames={}
    derived=STUDY_ROOT/'derived';derived.mkdir(exist_ok=True)
    for case in CASES:
        root=STUDY_ROOT/'cases'/case['id'];manifest=read(root/'complete.json')
        assert manifest['status']=='SUCCEEDED' and manifest['plan_sha256']==sha(STUDY_ROOT/'plan.json')
        for name,checksum in manifest['files'].items():assert sha(root/name)==checksum,(case['id'],name)
        item=read(root/'summary.json');item['status']='SUCCEEDED'
        item['implementation_sha256']=manifest.get('implementation_sha256',plan['identity']['implementation_sha256']);summaries.append(item)
        item['policy_audit']=audit_policy(root,case,frames)
        dump(derived/(case['id']+'_policy_audit.json'),item['policy_audit'])
        daily=pd.read_csv(root/'daily_records.csv');curves.append(dict(id=case['id'],label=case['label'],points=[dict(date=r.date[:10],value=r.returns_pct) for _,r in daily.iterrows()]))
        previous=100000.
        for year,group in daily.groupby(daily.date.str[:4]):
            end=float(group.total_value.iloc[-1]);years.append(dict(case=case['id'],year=year,return_pct=(end/previous-1)*100,ending_value=end));previous=end
        trades=pd.read_csv(root/'trades.csv');extra=trades.iloc[:,4]*case.get('extra_cost_bp',0)/10000
        clean=pd.DataFrame({'时间':trades.iloc[:,0],'证券':trades.iloc[:,1],'股数':trades.iloc[:,2],'价格':trades.iloc[:,3],
            '金额':trades.iloc[:,4],'佣金':trades.commission,'基础印花税':trades.tax-extra,'额外成交成本':extra,'总费用':trades.cost})
        assert (clean['基础印花税']>=-1e-7).all()
        clean.to_csv(derived/(case['id']+'_trades.csv'),index=False,encoding='utf-8-sig')
        item['execution_friction']=float(extra.sum());item['commission']=float(trades.commission.sum());item['stamp_tax']=float((trades.tax-extra).sum())
        first=trades[trades.iloc[:,0].str[:10]==daily.date.iloc[0][:10]]
        item['first_day_allocations']=[dict(code=s,notional=float(first.loc[first.iloc[:,1]==s].iloc[:,4].sum()),weight_pct=float(first.loc[first.iloc[:,1]==s].iloc[:,4].sum()/1000)) for s in FUNDS]
        item['first_day_cash']=float(daily.cash.iloc[0])
    base=summaries[0]
    for item in summaries:item['delta_return_pp']=item['return_pct']-base['return_pct'];item['delta_annual_pp']=item['annual_pct']-base['annual_pct']
    assets,groups,contribution,audit=attribution(REFERENCE_ROOT)
    for frame in [assets,groups]:frame['profit_share_pct']=frame.net_profit/base['net_profit']*100
    for frame,name in [(assets,'attribution_assets.csv'),(groups,'attribution_groups.csv'),(contribution,'attribution_daily.csv'),(pd.DataFrame(years),'annual_comparison.csv')]:frame.to_csv(STUDY_ROOT/name,index=False,encoding='utf-8-sig')
    dump(STUDY_ROOT/'attribution_audit.json',audit)
    result=dict(status='COMPLETED',completed=len(CASES),planned=len(CASES),plan=plan,cases=summaries,curves=curves,
        attribution_groups=groups.to_dict('records'),attribution_etfs=assets[assets.group=='ETF'].to_dict('records'),
        attribution_curve=[dict(date=r.date,stocks=r['股票']/1000,etf=r['ETF']/1000) for _,r in contribution.iterrows()],
        attribution_audit=audit,annual_comparison=years,live_trading=False,
        limitations=plan['limitations']+['贡献为对初始10万元的净利润贡献，不是独立股票/ETF收益率；ETF对照差额包含资产配置与资金使用差异，不能全部视为选股Alpha。',
            '价格滑点受原保护价裁剪，ETF观察价保护会限制滑点影响；额外20bp成本压力另行覆盖全资产经济摩擦。',
            '延迟为冻结决策后1/2个交易日执行，使用执行日开盘近似并重新校验现金/持仓；不是分钟级延迟或跨日有效挂单。'])
    dump(STUDY_ROOT/'summary.json',result)
    columns=['id','label','kind','ending_value','return_pct','annual_pct','max_drawdown_pct','delta_return_pp','fees','commission','stamp_tax','execution_friction']
    pd.DataFrame(summaries)[columns].to_csv(STUDY_ROOT/'case_summary.csv',index=False,encoding='utf-8-sig')
    rows=''.join(f"| {s['label']} | {s['ending_value']:,.2f} | {s['return_pct']:.2f}% | {s['annual_pct']:.2f}% | {s['max_drawdown_pct']:.2f}% | {s['delta_return_pp']:+.2f} | {s['fees']:,.2f} |\n" for s in summaries)
    attr=''.join(f"| {r.group} | {r.net_profit:,.2f} | {r.contribution_pp:.2f} | {r.profit_share_pct:.2f}% |\n" for _,r in groups.iterrows())
    etfs=''.join(f"| {r.code} | {r.net_profit:,.2f} | {r.contribution_pp:.2f} |\n" for _,r in assets[assets.group=='ETF'].iterrows())
    text='''# 小盘三正：收益归因、ETF对照与执行压力

2019—2025年，初始10万元，1699个交易日；原参数固定、排除北交所、全程离线、不接实盘。所有场景均为日线开盘近似，不能解释为真实9:35成交或未来收益预测。

[在QuantRadar查看](http://127.0.0.1:7242/?section=strategy-evaluation)。原策略基线逐字节复现已验收任务 `5b4f252d14284a66b70da1b6e50905b6` 的六类数值文件。

归因：期末市值＋累计卖出－累计买入－费用＋现金分红。包含未实现盈亏，逐日合计与账户净收益勾稽。下表贡献以初始10万元为分母，不能当成独立分仓的收益率。

| 部分 | 净利润（元） | 贡献（百分点） | 占总净利润 |
|---|---:|---:|---:|
'''+attr+'''
| ETF | 净利润（元） | 贡献（百分点） |
|---|---:|---:|
'''+etfs+'''
ETF对照一：三只ETF初始各1/3预算买入持有、不再平衡、分红留现金，整手和费用产生残余现金。对照二：取消股票、保留原1%预算/ETF逐日投入和5倍预算现金门槛。两组对照都是独立的10万元账户，与实际账户归因不同。收益差额同时包含选股、资产配置和资金使用差异，不能全部称为选股Alpha。

| 场景 | 期末资产（元） | 累计收益 | 250日年化 | 最大收盘回撤 | 相对基线（百分点） | 交易成本（元） |
|---|---:|---:|---:|---:|---:|---:|
'''+rows+'''
压力档位在计算前冻结，没有搜索或择优。压力场景针对完整原策略，ETF对照使用基线模型，不能据此断言同压力下相对ETF的输赢。费用基线沿用上一轮：股票/基金佣金万三、每笔最低5元，股票卖出模型印花税全区间千一、基金无印花税，不是逐日复原历史费率。佣金倍数同时作用比例佣金和每笔最低佣金，基础印花税保持基线；价格滑点在原单边12.3bp上加10/20bp，仍受源码保护价约束。ETF保护价为观察价，因此价格压力对ETF的影响受限。另用全资产额外20bp现金成本检验更保守的经济摩擦，主成交明细将基础印花税、佣金和额外成本分列；额外成本并非提高实际税率。

延迟场景每天仍按原规则选股，保存当日候选与预算，1/2个官方交易日后调用原交易逻辑；执行时重新读取当时价格、现金和持仓，保护价按执行时观察价生成。最后尚未到期决策不执行。这是日级决策执行滞后测试，不是虚构09:40报价，也不是让原A股日单跨日挂单。

逐场景独立核验现金、股数、收盘价格、NAV、北交所零成交及延迟因果顺序。原始CSV、费用分解、逐证券/逐日归因、年度对比、冻结计划和输入身份可下载。研究包不重复包含298MB原冻结行情/财务输入，在页面“冻结输入ZIP”或原回测5b4f252d14284a66b70da1b6e50905b6中下载该输入。财务历史修订、缺失报表、9:35行情、逐笔流动性及实际红利支付/税负限制均保留。ETF对照不依赖股票财务筛选，不能假定两者受财务版本不确定性的影响相同。完成研究不等于通过实盘验收，未连接资金账户或发送委托。
'''
    text=text.replace('5b4f252d14284a66b70da1b6e50905b6',REFERENCE_RUN)
    text+='\n本组使用修正301创业板限价识别后的统一执行模型。旧10%误识别输出保留于v1诊断目录，不用于本报告；场景参数未变，完整重跑。依据[深交所创业板交易规则说明](https://www.szse.cn/www/investor/knowledge/t20200729_580056.html)。\n'
    lookup={item['id']:item for item in summaries}
    stock=groups[groups.group=='股票'].iloc[0];etf=groups[groups.group=='ETF'].iloc[0]
    combined=lookup['combined']
    text+=f"\n本区间ETF贡献总净利润的{etf.profit_share_pct:.2f}%，股票贡献{stock.profit_share_pct:.2f}%；结果不能描述为主要由小盘选股产生。原策略250日年化{base['annual_pct']:.2f}%，预先设定的组合压力下为{combined['annual_pct']:.2f}%，下降{base['annual_pct']-combined['annual_pct']:.2f}个百分点。这表明执行成本与延迟会明显影响该历史结果；日线近似尚不能证明实盘可实现性。\n"
    (STUDY_ROOT/'REPORT.md').write_text(text,encoding='utf-8')
    reproduction=STUDY_ROOT/'reproduction';reproduction.mkdir(exist_ok=True)
    for relative in ['backend/quantradar2/small_three_evaluation.py','backend/quantradar2/evaluation_policy_audit.py','backend/quantradar2/dynamic_prepared.py','scripts/v2_small_three_evaluation.py','scripts/v2_small_three_evaluation_report.py','scripts/v2_small_three_evaluation_browser.py']:
        source=ROOT/relative;(reproduction/source.name).write_bytes(source.read_bytes())
    with zipfile.ZipFile(STUDY_ROOT/'evaluation.zip','w',compression=zipfile.ZIP_DEFLATED) as archive:
        for p in sorted(STUDY_ROOT.rglob('*')):
            if p.is_file() and 'attempts' not in p.relative_to(STUDY_ROOT).parts and p.suffix in {'.csv','.json','.md','.py','.log','.png'} and p.name!='artifacts.json':archive.write(p,p.relative_to(STUDY_ROOT).as_posix())
    files={p.relative_to(STUDY_ROOT).as_posix():sha(p) for p in sorted(STUDY_ROOT.rglob('*')) if p.is_file() and 'attempts' not in p.relative_to(STUDY_ROOT).parts and p.name!='artifacts.json' and p.suffix in {'.csv','.json','.md','.zip','.log','.png'}}
    dump(STUDY_ROOT/'artifacts.json',files)
    doc=ROOT/'docs/research/small-three-positive-evaluation';doc.mkdir(parents=True,exist_ok=True)
    for name in ['REPORT.md','plan.json','case_summary.csv','attribution_groups.csv','attribution_audit.json']:(doc/name).write_bytes((STUDY_ROOT/name).read_bytes())
    (doc/'VALIDATION.json').write_bytes((STUDY_ROOT/'validation/VALIDATION.json').read_bytes())
    if (STUDY_ROOT/'browser/ACCEPTANCE.json').exists():
        (doc/'ACCEPTANCE.json').write_bytes((STUDY_ROOT/'browser/ACCEPTANCE.json').read_bytes())
    print(pd.DataFrame(summaries)[columns].to_string(index=False),flush=True)

if __name__=='__main__':main()
