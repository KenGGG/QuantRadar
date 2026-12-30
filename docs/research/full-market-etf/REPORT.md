# 全市场ETF轮动买卖调优版（聚宽82617）接入检查

2026-11-08。状态：未完成回测；外部数据账号认证阻塞。

原附件逐字节保存到 examples/v2/full_market_etf_rotation_joinquant.py，模块实际加载通过，未修改策略、选池、交易时刻和参数。
已通过真实7242 API导入策略 cd50d185d9fa4f3fb5aa63e2c3d281da，修订95853965636747cb8e8ec7ce71c41339。
源码SHA256：19dea59e5047081b995f119d49924e6dab692ece1f66d203dcad107ee09a8be8。

实际分钟回测提交返回HTTP400：分钟预准备尚未支持；未创建任务，没有收益、净值或成交结果。
日线准备检查也未通过：全市场历史证券主表尚未接入。2019—2025年、10万元仅为诊断提交配置，并非用户已确认的最终研究区间。

## 已验证缺口

- BulletTrade jqdata兼容层未导出finance/query；get_fund_info虽已导出，QMT基类未实现。
- 需要历史ETF证券主表（含退市）、日基金份额FUND_SHARE_DAILY、带有效期的跟踪指数FUND_INVEST_TARGET、带公告日期的持仓FUND_PORTFOLIO_STOCK。
- 需要覆盖全历史动态池的日行情、分钟价量、复权与分红数据，以及相应冻结缓存/回放适配；当前实现只支持日频预准备。
- 原策略包含13:05风控、午后买卖、分钟趋势复检和every_bar止损。日线开盘近似会改变策略，不能直接替代。
- 本机配置中发现聚宽账号，安装有jqdatasdk；实际认证失败，异常类型Exception，已脱敏分类invalid_credentials。没有下载基金表，也未泄露账户或密码。

## 恢复条件

在本机恢复可认证且有上述历史表与分钟行情权限的JQData配置；或提供同等授权历史数据导出。不要在聊天中粘贴密码。数据源恢复后仍须实现并验证基金查询与全市场分钟缓存适配，再运行原版和独立审计，不能把数据授权恢复当作适配完成。

检查脚本：scripts/v2_full_market_etf_intake.py、scripts/v2_full_market_etf_jq_probe.py。
机器证据：var/quantradar2/research/full-market-etf/intake.json、jq-access.json。
原附件字节一致、三个Python文件语法解析和原策略模块加载通过。没有实盘、购买数据或改写现有策略结果。
