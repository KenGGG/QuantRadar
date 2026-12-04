"""Publish only the complete, independently audited same-data experiment."""
import csv
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'var/china-etf-policy/kronos-same-data-v1'
OUT=ROOT/'docs/research/china-etf-policy/kronos-same-data'
LABELS={'000300.SH':'沪深300','000016.SH':'上证50','000905.SH':'中证500',
        '399006.SZ':'创业板指','399001.SZ':'深证成指','000688.SH':'科创50','000852.SH':'中证1000'}


def main():
    package=json.loads((SOURCE/'all-results.json').read_text(encoding='utf-8'))
    audit=package['audit'];assert audit['passed'] and audit['accounts']==84
    results=package['results'];assert len(results)==14
    protocol=package['protocol'];rows=[]
    for result in results:
        for account in result['accounts']:
            if result['model']=='base' and account['strategy']!='KRONOS':continue
            rows.append(dict(symbol=result['symbol'],name=LABELS[result['symbol']],
                model=result['model'] if account['strategy']=='KRONOS' else 'control',**account))
    assert len(rows)==56
    for row in rows:row['execution']='next-close'
    common_rows=rows
    native=json.loads((SOURCE/'native-results.json').read_text(encoding='utf-8'))
    assert native['audit']['passed'] and len(native['accounts'])==56
    replay=json.loads((SOURCE/'gpu-replay.json').read_text(encoding='utf-8'))
    assert replay['passed'] and replay['model_assets']==14
    rows=[dict(name=LABELS[r['symbol']],**r) for r in native['accounts']]+common_rows
    observations={r['symbol']:r['rows']-249 for r in protocol['inputs']}
    for row in rows:
        row['observations']=observations[row['symbol']]
        row['annualization_extrapolated']=row['observations']<250
    def get(symbol,strategy,model,cost,execution='next-open'):
        return next(r for r in rows if r['symbol']==symbol and r['strategy']==strategy and
                    r['model']==model and r['cost_bps']==cost and r['execution']==execution)
    primary=[get(s,'KRONOS','trained',20) for s in LABELS]
    ma=[get(s,'MA20','control',20) for s in LABELS]
    hold=[get(s,'BUY_HOLD','control',20) for s in LABELS]
    counts=dict(annual_above_ma=sum(a['annual_return']>b['annual_return'] for a,b in zip(primary,ma)),
        drawdown_below_ma=sum(a['max_drawdown']<b['max_drawdown'] for a,b in zip(primary,ma)),
        annual_above_hold=sum(a['annual_return']>b['annual_return'] for a,b in zip(primary,hold)),
        strictly_dominates_ma=sum(a['annual_return']>b['annual_return'] and a['max_drawdown']<b['max_drawdown']
                                 for a,b in zip(primary,ma)))
    OUT.mkdir(parents=True,exist_ok=True)
    columns=['symbol','name','model','strategy','execution','start','end','observations','annualization_extrapolated',
        'cost_bps','initial_cash','final_equity','profit_cny','total_return','annual_return','max_drawdown',
        'sharpe','turnover','closed_trades','exposure','total_fees_cny']
    with (OUT/'accounts.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    (OUT/'RESULT.json').write_text(json.dumps(dict(summary=counts,unique_account_configurations=112,
        independent_audit_records=140,native=native,gpu_replay=replay,
        upstream_provenance=json.loads((SOURCE/'upstream-provenance.json').read_text(encoding='utf-8')),
        **package),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    text='''# Kronos同数据、10万元对照结果

原始版与微调版均使用此前技术指标模拟的七份QMT价格快照，逐字节一致；没有换成2025年的旧Kronos成绩。各指数先留250个交易日输入历史，再在相同可预测区间比较。初始10万元、分数指数单位，非整数手ETF账户。

科创50共同区间只有127个交易日，年化为短期收益外推；不能与其他指数的长历史年化直接横比。各指数只在其自身相同区间内比较。

微调版为主比较，原始版为固定对照。两者都使用现有权重、250日输入、5日预测、T0.6、top_p0.9、10路径、seed20251011；没有训练、选参或按收益换种子。空仓时预测第五日收益严格>0.5%才进入，预测第五日收盘退出；持仓期间忽略新信号。

主要展示直接调用QuantRadar已有kronos_research.backtest的次日开盘入场版本，并给MA20、持有提供相同次日开盘执行和费用规则。另保留统一次日收盘的对照；两套账本使用完全相同的Kronos预测和进出场日期，分别比较，不按结果选择成交时点。原生开盘账户买入费用按实际成交额计（cash/(1+fee)），旧统一收盘账户按原有比例权益扣费定义保留；两者均明确标记。

**权重在这些历史日期不可得。微调训练2010-2022、验证2023-2024，与本次截至2021年的数据有时间重叠；原始预训练样本重叠未独立核定。全部结果是现有权重的回顾诊断，不是点时样本外成绩，也不证明可执行ETF投资收益。**

'''
    text+=f"扣除每边20bp后，主微调版年化超过MA20：{counts['annual_above_ma']}/7；回撤低于MA20：{counts['drawdown_below_ma']}/7；同时提高年化并降低回撤：{counts['strictly_dominates_ma']}/7；年化超过持有：{counts['annual_above_hold']}/7。不能据少数指数或较低持仓比例的低回撤宣称普遍有效。\n\n"
    for execution,cost in [('next-open',20),('next-open',0),('next-close',20),('next-close',0)]:
        text+=f'## {execution}，每边{cost}bp：年化收益 / 最大回撤幅度\n\n'
        text+='|指数|共同区间|微调Kronos|原始Kronos|MA20|买入持有|微调期末资金|\n|---|---|---:|---:|---:|---:|---:|\n'
        for symbol,label in LABELS.items():
            block=[get(symbol,'KRONOS','trained',cost,execution),get(symbol,'KRONOS','base',cost,execution),
                get(symbol,'MA20','control',cost,execution),get(symbol,'BUY_HOLD','control',cost,execution)]
            fmt=lambda r:f"{r['annual_return']*100:.2f}% / {r['max_drawdown']*100:.2f}%"
            text+=f"|{label}|{block[0]['start']}至{block[0]['end']}|"+'|'.join(fmt(r) for r in block)+f"|{block[0]['final_equity']:,.2f}元|\n"
        text+='\n'
    text+='''## 审计与边界

14项模型/指数推理全部完成，开盘/收盘两套执行共112份独立账户配置，140份审计记录（含重复控制核对）。统一收盘账户由独立现金账核算；QuantRadar原生开盘Kronos账户由完整交易乘积及每日持仓估值独立重构，开盘控制账户由独立开盘切换收益公式重构。每个预测的标的、seed、过去窗口哈希和五日目标日历均核对，导出预测数值逐格等于内容哈希核验后的规范缓存；两个模型的相同收盘MA20和持有账本逐字节一致。原生开盘入场/退出日期与共同预测决策逐笔一致。另完成42个时点真实GPU重新推理和14个时点未来价格扰动，数值完全相同；这属于抽样重推理，不冒充全部预测重新推理。上游92个文件与固定归档核对一致。所有原始输入、预测缓存、决策和账本位于var/china-etf-policy/kronos-same-data-v1。

并行进度文件竞争曾造成微调任务中断；保留中断记录和预测缓存，改顺序恢复，未换模型/参数/seed。这里的20bp是每边比例成本，不含最低佣金、整数手、流动性、ETF分红和跟踪偏差。两个模型和所有指数结果完整保留，不选择最佳指数或最佳种子来替代主结果。前250日预热和尾部无法形成完整五日目标的信号限制统一披露。

五篇报告原始数据与作者口径问题仍未解决。本实验不使原五篇严格复现通过，不启动以其为前提的ETF自动优化，也没有真实订单。
'''
    (OUT/'REPORT.md').write_text(text,encoding='utf-8')
    catalog_path=ROOT/'backend/quantradar2/report_catalog.json'
    catalog=json.loads(catalog_path.read_text(encoding='utf-8'))
    identity='kronos-same-data-comparison';catalog=[r for r in catalog if r['id']!=identity]
    steps=[]
    for symbol,label in LABELS.items():
        a=get(symbol,'KRONOS','trained',20)
        local=[]
        for strategy,model,title in [('KRONOS','trained','微调Kronos'),('KRONOS','base','原始Kronos'),
                                     ('MA20','control','MA20'),('BUY_HOLD','control','买入持有')]:
            r=get(symbol,strategy,model,20)
            local.append(f"{title}：净年化{r['annual_return']*100:.2f}%，累计{r['total_return']*100:.2f}%，最大回撤{r['max_drawdown']*100:.2f}%，期末{r['final_equity']:,.2f}元。")
        close=get(symbol,'KRONOS','trained',20,'next-close')
        local.append(f"另保留相同预测的次日收盘微调版：年化{close['annual_return']*100:.2f}%，最大回撤{close['max_drawdown']*100:.2f}%；完整四张对照表见报告。")
        steps.append(dict(id=symbol.lower().replace('.','-'),title=label+'同数据对照',
            original=[f"使用此前冻结QMT行情，共同评价{a['start']}至{a['end']}；初始10万元，每边20bp，次日开盘执行。",
                      '固定现有Kronos参数与种子；不使用新训练、参数搜索或2025旧成绩。'],
            local=local,status='different',verified=True,
            difference='本地现有权重晚于回测日期；属于回顾诊断，不是点时样本外或可执行ETF账户。'))
    catalog.append(dict(id=identity,title='Kronos：同一行情、10万元的收益与回撤对照',institution='QuantRadar2本地模型实验',
        published_date='2026-11-08',adapter='paper',scope='七指数同快照 · 原始/微调固定版 · 权重晚于回测日期 · 非样本外验证',
        study=dict(status_label='真实推理与独立账本通过 · 历史诊断',metrics=[
            dict(label='微调年化超过MA20（每边20bp）',value=f"{counts['annual_above_ma']} / 7"),
            dict(label='微调回撤低于MA20（每边20bp）',value=f"{counts['drawdown_below_ma']} / 7"),
            dict(label='每份账户初始资金',value='10 万元')]),steps=steps))
    catalog_path.write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(counts,ensure_ascii=False))


if __name__=='__main__':main()
