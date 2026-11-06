# 回测 Agent 运行记录

采用一次开发阶段和独立验证阶段。每个指数分别评估 2000–2014 共 15 个年度账户。模型拟合截止于首个测试交易日前的最近收盘，且训练标签成熟必须严格早于该收盘。每个拟合只取成熟观测中的月度末条，保留一年收益路径均完整的行。策略于该收盘生成首个目标，模拟在下一美国收盘成交。确认期按 2015–2019 与 2020 至快照分开，第二段使用已经冻结的规则于 2020 边界重新拟合。两个确认窗口都按最初现金独立计费。

## 真实迭代

| 指数 | 轮次 | 新规则数 | 本轮最高年度中位分 | 失败诊断与下一步变更 |
|---|---:|---:|---:|---|
| 标普 500 | 1 | 8 | −0.81 个百分点 | 反弹与趋势分数未有效降低回撤。提出额外的波动压力否决和依据未来下行目标分级降仓 |
| 标普 500 | 2 | 2 | −6.01 个百分点 | 压力分级降仓的收益和参与拖累，年度仅 13.3% 为正，未超过首轮 |
| 纳斯达克 100 | 1 | 8 | −0.67 个百分点 | 反弹分数对最强简单对照缺乏一致性。提出连续三日确认并保留快速退出，以及独立压力否决 |
| 纳斯达克 100 | 2 | 3 | −1.71 个百分点 | 连续确认在 40.0% 的年份正分，仍低于 55% 门槛，且中位分为负 |

两指数均在第二轮结束后触发 20 bp 改善门槛。每个候选的父规则、失败类型、变更依据、训练数据最后日期、目标系数及年度指标都在 development.json。两个独立排名首位均为 recovery:return:asymmetric，仅作为冻结诊断。两个确认区间里，该规则在每个指数均于首日成交后持续满仓，因此与全仓买入持有的逐日净值完全相同。全部相对全仓持有的配对块自举 p 值为 1。即使某个对照单独胜出也不能满足所有对照的预注册门槛。没有候选进入 ETF 映射。

## 重放

从项目根目录运行：

```powershell
$Study = 'docs/research/qdii-timing/early-turn/discovery'
.venv-v2/Scripts/python.exe "$Study/engine.py" develop --output var/qdii-discovery-replay
.venv-v2/Scripts/python.exe "$Study/engine.py" validate --output var/qdii-discovery-replay
```

正式封存在北京时间 22:34:53 写入，验证指标在 22:35:07 生成。独立目录 var/qdii-discovery-replay-20261106 的 development.json、seal.json、validation.csv、validation_years.csv、daily.csv.gz、targets.csv.gz 和 qualification.json 全部逐字节一致。初次开发调用在生成封存前因预测首日早于拟合截止的 API 校验失败，纠正为在上一个收盘前完成拟合。正式封存后没有改动候选、窗口和计算代码。

[逐轮记录](results/development.json) · [冻结验证](results/validation.csv) · [拟合诊断](results/fit_diagnostics.json) · [资格门槛](results/qualification.json)
