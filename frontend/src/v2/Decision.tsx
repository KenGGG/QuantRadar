import { useCallback, useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Col,
  Descriptions,
  Divider,
  Empty,
  InputNumber,
  Row,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Tooltip,
  Typography,
  message,
} from 'antd';
import { ArrowLeftOutlined, ArrowRightOutlined, ReloadOutlined } from '@ant-design/icons';
import {
  BUDGET_KEYS,
  BUDGET_LABELS,
  DEFAULT_BUDGETS,
  asOfMetrics,
  budgetToPercent,
  daysUpTo,
  drawdownEpisode,
  defaultDate,
  fillsForSignal,
  fillStatusColor,
  fillStatusLabel,
  findDay,
  formatDrawdown,
  formatMoney,
  formatPercent,
  formatShares,
  formatSignedShares,
  hasNoSignal,
  holdingCount,
  netOrderLegs,
  nextDate,
  percentToBudget,
  plainPercent,
  previousDate,
  recentRebalances,
  riskNotes,
  shareAction,
  signalBudgetNote,
  signalTargetNote,
  stateColor,
  stateLabel,
  strategyName,
  unallocatedCash,
  validateBudgets,
  withinScreeningLine,
  equityCurve,
} from './DecisionLogic';
import type {
  AsOfMetrics,
  Budgets,
  BudgetKey,
  Comparison,
  DecisionDay,
  DecisionResponse,
  DecisionSource,
  Fill,
} from './DecisionLogic';
import './decision.css';

class DecisionApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = 'DecisionApiError';
    this.status = status;
  }
}

async function apiDecision<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch('/api/v2' + path, {
      method,
      signal: controller.signal,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    const payload = await response.json().catch(() => ({ detail: response.statusText }));
    if (!response.ok) {
      const detail = (payload as { detail?: unknown })?.detail;
      throw new DecisionApiError(
        typeof detail === 'string' ? detail : JSON.stringify(detail ?? response.statusText),
        response.status,
      );
    }
    return payload as T;
  } catch (e) {
    if (controller.signal.aborted) throw Error('请求超时，请稍后重试');
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

/** Shared data source for both decision pages; GET and POST follow the frozen contract. */
export function useDecision() {
  const [data, setData] = useState<DecisionResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiDecision<DecisionResponse>('/decision'));
    } catch (e) {
      // A failed refresh is a data block: never keep showing stale plans.
      setError((e as Error).message);
      setData(null);
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => {
    void load();
  }, [load]);
  const save = useCallback(async (budgets: Budgets) => {
    setLoading(true);
    setError(null);
    try {
      const result = await apiDecision<DecisionResponse>('/decision', 'POST', { budgets });
      setData(result);
      return result;
    } catch (e) {
      setError((e as Error).message);
      // 422 is a form problem; 409/network/server errors are data blocks, so
      // drop the old result instead of mistaking it for a fresh signal.
      const status = e instanceof DecisionApiError ? e.status : 0;
      if (status !== 422) setData(null);
      throw e;
    } finally {
      setLoading(false);
    }
  }, []);
  return { data, loading, error, reload: load, save };
}

function DecisionLoading() {
  return (
    <div className="dc-state">
      <Spin size="large" tip="正在读取历史模拟数据…">
        <div className="dc-spin-box" />
      </Spin>
    </div>
  );
}

function DecisionBlocked({ error, onRetry }: { error: string; onRetry: () => void }) {
  return (
    <div className="dc-state dc-blocked">
      <Alert
        type="error"
        showIcon
        message="暂无可用的决策数据"
        description={
          <Space direction="vertical" size={10}>
            <span>{error}</span>
            <span>
              该状态表示历史模拟数据缺失或未通过校验。系统不会生成或展示任何模拟成交，也不会把最终业绩当作当日信号。
            </span>
            <Button icon={<ReloadOutlined />} onClick={onRetry}>
              重新加载
            </Button>
          </Space>
        }
      />
    </div>
  );
}

function DecisionHeader({
  title,
  runId,
  source,
  onReload,
}: {
  title: string;
  runId: string;
  source: DecisionSource;
  onReload: () => void;
}) {
  const shortRunId = runId.length > 12 ? `${runId.slice(0, 8)}…` : runId;
  return (
    <div className="dc-head">
      <div>
        <h2>{title}</h2>
        <div className="dc-head-meta">
          已核对 {source.start} 至 {source.end} · {source.label}
        </div>
      </div>
      <Space wrap>
        <Tag color="geekblue">历史模拟</Tag>
        <Tooltip title={`完整运行号：${runId}`}>
          <Tag className="dc-run-id">运行 {shortRunId}</Tag>
        </Tooltip>
        <Button icon={<ReloadOutlined />} onClick={onReload}>
          刷新
        </Button>
      </Space>
    </div>
  );
}

function AsOfMetricsStrip({ metrics }: { metrics: AsOfMetrics }) {
  const items = [
    { label: '累计收益', value: formatPercent(metrics.total_return), tone: metrics.total_return >= 0 ? 'up' : 'down' },
    { label: '最大回撤', value: formatDrawdown(metrics.max_drawdown), tone: '' },
    { label: '已成交笔数', value: String(metrics.fill_count), tone: '' },
    { label: '累计费用', value: formatMoney(metrics.fees), tone: '' },
    { label: '截止信号日', value: metrics.asOf || '—', tone: '' },
  ];
  return (
    <>
      <div className="dc-metrics">
        {items.map((item) => (
          <div className="dc-metric" key={item.label}>
            <span>{item.label}</span>
            <strong className={item.tone}>{item.value}</strong>
          </div>
        ))}
      </div>
      <div className="dc-asof-note">
        以上指标仅统计至 {metrics.asOf || '所选日'}（含当日）的权益与回执，不使用所选日之后的权益、成交或筛选结论。
      </div>
    </>
  );
}

interface CurvePoint {
  date: string;
  value: number;
}
function CurveChart({
  points,
  label,
  color = '#285fa8',
  height = 150,
  fill = false,
}: {
  points: CurvePoint[];
  label: string;
  color?: string;
  height?: number;
  fill?: boolean;
}) {
  if (points.length < 2) return <div className="dc-chart-empty">暂无足够数据绘制曲线</div>;
  const values = points.map((p) => p.value).filter((v) => Number.isFinite(v));
  let min = Math.min(...values);
  let max = Math.max(...values);
  if (max - min < 1e-12) {
    min -= 1;
    max += 1;
  }
  const width = 600;
  const pad = 8;
  const x = (i: number) => pad + (i / (points.length - 1)) * (width - 2 * pad);
  const y = (v: number) => height - pad - ((v - min) / (max - min)) * (height - 2 * pad);
  const line = points.map((p, i) => `${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(' ');
  const area = `${x(0).toFixed(1)},${height - pad} ${line} ${x(points.length - 1).toFixed(1)},${height - pad}`;
  return (
    <svg
      className="dc-chart"
      role="img"
      aria-label={label}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
    >
      <title>{label}</title>
      {[0.25, 0.5, 0.75].map((f) => (
        <line
          key={f}
          x1={0}
          x2={width}
          y1={pad + f * (height - 2 * pad)}
          y2={pad + f * (height - 2 * pad)}
          stroke="#e8edf3"
          strokeWidth={1}
        />
      ))}
      {fill && <polygon points={area} fill={color} opacity={0.12} />}
      <polyline
        points={line}
        fill="none"
        stroke={color}
        strokeWidth={2}
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

export function DecisionCockpit() {
  const { data, loading, error, reload } = useDecision();
  const [date, setDate] = useState('');
  const [showFills, setShowFills] = useState(false);
  const days = data?.days ?? [];
  useEffect(() => {
    if (days.length && !days.some((d) => d.date === date)) {
      setDate(defaultDate(days));
      setShowFills(false);
    }
  }, [days, date]);

  if (loading && !data) return <DecisionLoading />;
  if (error && !data) return <DecisionBlocked error={error} onRetry={reload} />;
  if (!data || days.length === 0) {
    return (
      <div className="dc-state">
        <Empty description="历史模拟没有可查看的交易日" />
      </div>
    );
  }

  const current = findDay(days, date) ?? days[days.length - 1];
  const index = days.findIndex((d) => d.date === current.date);
  // Only compute receipts after the user actively expands them; no count or
  // status may leak before that point.
  const receipts = showFills ? fillsForSignal(days, current.date) : [];
  const recent = recentRebalances(days, 6, current.date);
  const asOf = asOfMetrics(days, current.date, data.initial_cash);
  const curve = equityCurve(daysUpTo(days, current.date)).map((d) => ({ date: d.date, value: d.equity }));
  const risks = riskNotes(current);
  const silent = hasNoSignal(current);
  const held = holdingCount(current.positions);
  const legs = netOrderLegs(current.orders);
  const holdDetail =
    held > 0
      ? `无需调整，维持现有持仓：${current.positions
          .filter((p) => p.shares > 0)
          .map((p) => `${data.instruments[p.symbol] ?? p.symbol}（${p.symbol}）${p.shares} 份`)
          .join('、')}。`
      : '无需调整，当前空仓。';

  const navigate = (target: string) => {
    if (!target) return;
    setDate(target);
    setShowFills(false);
  };

  const positionColumns = [
    {
      title: '代码',
      dataIndex: 'symbol',
      key: 'symbol',
      render: (symbol: string) => <span className="dc-code">{symbol}</span>,
    },
    {
      title: '名称',
      key: 'name',
      render: (_: unknown, row: DecisionDay['positions'][number]) =>
        data.instruments[row.symbol] ?? '—',
    },
    {
      title: '持有份额',
      dataIndex: 'shares',
      key: 'shares',
      align: 'right' as const,
      render: (v: number) => (v === 0 ? '待买' : formatShares(v)),
    },
    {
      title: '实际权重',
      dataIndex: 'weight',
      key: 'weight',
      align: 'right' as const,
      render: (v: number) => formatPercent(v, 1),
    },
    {
      title: '目标权重',
      dataIndex: 'target',
      key: 'target',
      align: 'right' as const,
      render: (v: number) => formatPercent(v, 1),
    },
    {
      title: '策略贡献',
      dataIndex: 'parts',
      key: 'parts',
      render: (parts: Record<string, number>) => {
        const entries = Object.entries(parts ?? {});
        return entries.length
          ? entries.map(([k, v]) => `${strategyName(k)} ${(v * 100).toFixed(0)}%`).join('、')
          : '—';
      },
    },
  ];

  const orderColumns = [
    {
      title: '基金',
      dataIndex: 'symbol',
      key: 'symbol',
      render: (symbol: string) => (
        <span>
          <span className="dc-code">{symbol}</span>
          <span className="dc-fund-name"> {data.instruments[symbol] ?? ''}</span>
        </span>
      ),
    },
    {
      title: '动作',
      dataIndex: 'shares',
      key: 'action',
      render: (v: number) => (
        <Tag color={v > 0 ? 'red' : v < 0 ? 'green' : 'default'}>{shareAction(v)}</Tag>
      ),
    },
    {
      title: '增减份额',
      dataIndex: 'shares',
      key: 'shares',
      align: 'right' as const,
      render: (v: number) => (
        <span className={v > 0 ? 'dc-buy' : v < 0 ? 'dc-sell' : ''}>{formatSignedShares(v)}</span>
      ),
    },
    { title: '原因', dataIndex: 'reason', key: 'reason' },
  ];

  const fillColumns = [
    {
      title: '信号日',
      dataIndex: 'signal_date',
      key: 'signal_date',
      render: (v: string) => <span className="dc-code">{v}</span>,
    },
    {
      title: '基金',
      dataIndex: 'symbol',
      key: 'symbol',
      render: (symbol: string) => (
        <span>
          <span className="dc-code">{symbol}</span>
          <span className="dc-fund-name"> {data.instruments[symbol] ?? ''}</span>
        </span>
      ),
    },
    {
      title: '动作',
      dataIndex: 'shares',
      key: 'action',
      render: (v: number) => <Tag color={v > 0 ? 'red' : v < 0 ? 'green' : 'default'}>{shareAction(v)}</Tag>,
    },
    {
      title: '状态',
      dataIndex: 'status',
      key: 'status',
      render: (v: Fill['status']) => <Tag color={fillStatusColor(v)}>{fillStatusLabel(v)}</Tag>,
    },
    {
      title: '委托',
      dataIndex: 'requested',
      key: 'requested',
      align: 'right' as const,
      render: (v: number) => formatSignedShares(v),
    },
    {
      title: '成交',
      dataIndex: 'shares',
      key: 'shares',
      align: 'right' as const,
      render: (v: number) => formatSignedShares(v),
    },
    {
      title: '价格',
      dataIndex: 'price',
      key: 'price',
      align: 'right' as const,
      render: (v: number | null) => (v === null ? '无价' : v.toFixed(3)),
    },
    {
      title: '费用',
      dataIndex: 'fee',
      key: 'fee',
      align: 'right' as const,
      render: (v: number) => formatMoney(v),
    },
    { title: '说明', dataIndex: 'reason', key: 'reason' },
  ];

  return (
    <div className="decision-page">
      <DecisionHeader title="投资驾驶舱" runId={data.run_id} source={data.source} onReload={reload} />
      <Card size="small" className="dc-summary" title="操作摘要">
        <div className="dc-summary-head">
          <span className="dc-summary-date">所选信号日 {current.date}</span>
          <Tag color={stateColor(current.state)}>{stateLabel(current.state)}</Tag>
        </div>
        <div className="dc-summary-conclusion">
          {current.state === 'blocked'
            ? '数据核验未通过，计划已冻结，不生成新调仓单。'
            : current.state === 'hold'
              ? holdDetail
              : legs.buys.length || legs.sells.length
                ? '按当日收盘计划，在下一交易日开盘执行调仓。'
                : '当日有调仓计划，但净额为零，无需下单。'}
        </div>
        <div className="dc-summary-history">仅历史复盘 · 非当日信号，也不代表未来成交</div>
        {current.state === 'plan' && (legs.buys.length > 0 || legs.sells.length > 0) && (
          <div className="dc-summary-legs">
            {legs.buys.length > 0 && (
              <div className="dc-summary-leg">
                <Tag color="red">净买入</Tag>
                {legs.buys.map((leg) => (
                  <span key={leg.symbol} className="dc-summary-item">
                    {data.instruments[leg.symbol] ?? leg.symbol}（{leg.symbol}）{leg.shares} 份
                  </span>
                ))}
              </div>
            )}
            {legs.sells.length > 0 && (
              <div className="dc-summary-leg">
                <Tag color="green">净卖出</Tag>
                {legs.sells.map((leg) => (
                  <span key={leg.symbol} className="dc-summary-item">
                    {data.instruments[leg.symbol] ?? leg.symbol}（{leg.symbol}）{Math.abs(leg.shares)} 份
                  </span>
                ))}
              </div>
            )}
          </div>
        )}
        <div className="dc-summary-timing">成交为下一交易日开盘模拟，计划仅依据当日收盘前已知数据生成。</div>
      </Card>
      {error && <Alert type="warning" message="更新失败，仍显示上次结果" description={error} closable />}
      {data.source.warnings.length > 0 && (
        <Alert
          type="warning"
          showIcon
          message={`数据提示：${data.source.warnings.length} 条`}
          description={
            <details className="dc-warning-details">
              <summary>查看详情</summary>
              <ul>
                {data.source.warnings.map((warning, i) => (
                  <li key={i}>{warning}</li>
                ))}
              </ul>
            </details>
          }
        />
      )}
      <AsOfMetricsStrip metrics={asOf} />

      <Row gutter={[12, 12]} align="top">
        <Col xs={24} md={9}>
          <Card size="small" title="信号日 / 最近调仓" className="dc-card">
            <Select
              aria-label="选择信号日"
              style={{ width: '100%' }}
              value={current.date}
              showSearch
              optionFilterProp="label"
              options={days.map((d) => ({ value: d.date, label: d.date }))}
              onChange={navigate}
            />
            <div className="dc-day-nav">
              <Button
                size="small"
                icon={<ArrowLeftOutlined />}
                disabled={index <= 0}
                onClick={() => navigate(previousDate(days, current.date))}
              >
                上一日
              </Button>
              <span>{current.date}</span>
              <Button
                size="small"
                disabled={index < 0 || index >= days.length - 1}
                onClick={() => navigate(nextDate(days, current.date))}
              >
                下一日
                <ArrowRightOutlined />
              </Button>
            </div>
            <Divider style={{ margin: '10px 0' }} />
            <div className="dc-mini-label">快捷翻看最近调仓</div>
            <div className="dc-rebalances">
              {recent.length ? (
                recent.map((d) => (
                  <Button
                    key={d.date}
                    size="small"
                    type={d.date === current.date ? 'primary' : 'default'}
                    onClick={() => navigate(d.date)}
                  >
                    {d.date}
                  </Button>
                ))
              ) : (
                <span className="dc-muted">暂无调仓日</span>
              )}
            </div>
          </Card>
        </Col>
        <Col xs={24} md={15}>
          <Card
            size="small"
            title={`当日概览 · ${current.date}`}
            className="dc-card"
            extra={<Tag color={stateColor(current.state)}>{stateLabel(current.state)}</Tag>}
          >
            <Row gutter={[8, 8]}>
              <Col xs={12} sm={6}>
                <Statistic title="收盘权益" value={current.equity} formatter={(v) => formatMoney(Number(v))} />
              </Col>
              <Col xs={12} sm={6}>
                <Statistic title="现金" value={current.cash} formatter={(v) => formatMoney(Number(v))} />
              </Col>
              <Col xs={12} sm={6}>
                <Statistic title="当日回撤" value={formatDrawdown(current.drawdown)} />
              </Col>
              <Col xs={12} sm={6}>
                <Statistic title="持仓数量" value={held} suffix="只" />
              </Col>
            </Row>
            <div className="dc-chart-wrap">
              <CurveChart points={curve} label="历史模拟资金曲线" fill />
              <div className="dc-chart-caption">
                历史模拟资金曲线 · 截至 {current.date}（含当日），不绘制该日之后的权益 · 不代表未来业绩
              </div>
            </div>
          </Card>
        </Col>
      </Row>

      <Card size="small" title={`收盘持仓与目标 · ${current.date}`} className="dc-card">
        <Table
          rowKey="symbol"
          size="small"
          dataSource={current.positions}
          columns={positionColumns}
          pagination={false}
          scroll={{ x: 'max-content' }}
          locale={{ emptyText: '当日无持仓' }}
        />
      </Card>

      <Row gutter={[12, 12]} align="top">
        <Col xs={24} md={12}>
          <Card size="small" title={`当日信号 · ${current.date}`} className="dc-card">
            {current.signals.length ? (
              <Space direction="vertical" size={10} style={{ width: '100%' }}>
                {current.signals.map((signal, i) => (
                  <div className="dc-signal" key={i}>
                    <Tag color="blue">{strategyName(signal.strategy)}</Tag>
                    <div className="dc-signal-budget">
                      {signalBudgetNote(data.budgets[signal.strategy as BudgetKey] ?? 0)}
                    </div>
                    <div className="dc-signal-targets">
                      目标（本策略内占比）：{signalTargetNote(signal.targets)}
                    </div>
                    <div className="dc-signal-reason">{signal.reason || '未说明原因'}</div>
                  </div>
                ))}
              </Space>
            ) : (
              <Empty description="无新信号" image={Empty.PRESENTED_IMAGE_SIMPLE} />
            )}
          </Card>
        </Col>
        <Col xs={24} md={12}>
          <Card size="small" title={`调仓计划 · ${current.date} 收盘生成`} className="dc-card">
            <Table
              rowKey="symbol"
              size="small"
              dataSource={current.orders}
              columns={orderColumns}
              pagination={false}
              scroll={{ x: 'max-content' }}
              locale={{
                emptyText:
                  current.state === 'blocked' ? '计划已冻结，不展示调仓单' : '无需调整',
              }}
            />
          </Card>
        </Col>
      </Row>

      <Card
        size="small"
        className="dc-card"
        title={`下一日开盘回执 · 归属信号日 ${current.date}`}
        extra={
          <Button size="small" onClick={() => setShowFills((v) => !v)}>
            {showFills ? '收起回执' : '展开下一日回执'}
          </Button>
        }
      >
        {showFills ? (
          <>
            <Typography.Text type="secondary" className="dc-fill-note">
              模拟时点为下一交易日开盘，仅依据该开盘前已知的信息，不使用当日收盘价或当日总量；缺开盘价、停牌及涨跌停按研究代理规则拒绝，拒绝也留痕，未成交部分不自动追单。
            </Typography.Text>
            <Table
              rowKey={(row) => `${row.symbol}-${row.signal_date}-${row.status}-${row.requested}`}
              size="small"
              dataSource={receipts}
              columns={fillColumns}
              pagination={false}
              scroll={{ x: 'max-content' }}
              locale={{ emptyText: '该信号日没有对应的下一日回执' }}
            />
          </>
        ) : (
          <div className="dc-muted">
            回执在下一交易日开盘产生，并按所属信号日归集到 {current.date}。
          </div>
        )}
      </Card>

      <Card size="small" title="关键风险与信号状态" className="dc-card">
        <Space wrap className="dc-risk-line">
          {current.state === 'blocked' ? (
            <Tag color="red">暂停核验：计划已冻结，请检查数据</Tag>
          ) : (
            <>
              {risks.length ? (
                <Tag color="red">{risks.length} 项数据问题</Tag>
              ) : (
                <Tag color="green">无数据质量问题</Tag>
              )}
              {silent && <Tag color="gold">无新信号 · 维持现有持仓</Tag>}
            </>
          )}
        </Space>
        {risks.length > 0 && (
          <details className="dc-warning-details">
            <summary>查看风险详情</summary>
            <ul>
              {risks.map((note, i) => (
                <li key={i}>{note}</li>
              ))}
            </ul>
          </details>
        )}
      </Card>
    </div>
  );
}

export function DecisionPortfolio() {
  const { data, loading, error, reload, save } = useDecision();
  const [percents, setPercents] = useState<Record<BudgetKey, number>>(() => ({
    rotation: budgetToPercent(DEFAULT_BUDGETS.rotation),
    trend: budgetToPercent(DEFAULT_BUDGETS.trend),
    bond: budgetToPercent(DEFAULT_BUDGETS.bond),
  }));
  const [draft, setDraft] = useState<Budgets>({ ...DEFAULT_BUDGETS });
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!data) return;
    setDraft({ ...data.budgets });
    setPercents({
      rotation: budgetToPercent(data.budgets.rotation),
      trend: budgetToPercent(data.budgets.trend),
      bond: budgetToPercent(data.budgets.bond),
    });
    setFormError(null);
  }, [data]);

  const validation = validateBudgets(draft);
  const cash = unallocatedCash(draft);

  function setBudget(key: BudgetKey, raw: number | null) {
    const value = typeof raw === 'number' && Number.isFinite(raw) ? Math.min(100, Math.max(0, raw)) : 0;
    setPercents((prev) => ({ ...prev, [key]: value }));
    setDraft((prev) => ({ ...prev, [key]: percentToBudget(value) }));
    setFormError(null);
  }

  async function onSave() {
    if (validation) {
      setFormError(validation);
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      await save(draft);
      message.success('预算已保存，并从 10 万元按新配置重新模拟');
    } catch (e) {
      setFormError(`保存失败：${(e as Error).message}`);
    } finally {
      setSaving(false);
    }
  }

  if (loading && !data) return <DecisionLoading />;
  if (error && !data) return <DecisionBlocked error={error} onRetry={reload} />;
  if (!data) {
    return (
      <div className="dc-state">
        <Empty description="暂无组合配置" />
      </div>
    );
  }

  const equity = equityCurve(data.days).map((d) => ({ date: d.date, value: d.equity }));
  const drawdown = equityCurve(data.days).map((d) => ({ date: d.date, value: -d.drawdown }));
  const comparisons: Comparison[] = [
    {
      label: '当前组合',
      total_return: data.metrics.total_return,
      max_drawdown: data.metrics.max_drawdown,
      fees: data.metrics.fees,
      fill_count: data.metrics.fill_count,
    },
    ...data.comparisons,
  ];
  const episode = drawdownEpisode(data.days);
  const withinLine = withinScreeningLine(data.metrics.max_drawdown, data.threshold);
  const lastDay = data.days[data.days.length - 1] ?? null;
  const actualTargets = lastDay ? lastDay.positions.filter((p) => p.target > 0) : [];

  return (
    <div className="decision-page">
      <DecisionHeader title="策略组合" runId={data.run_id} source={data.source} onReload={reload} />
      {error && <Alert type="warning" message="更新失败，仍显示上次结果" description={error} closable />}
      <Card size="small" className="dc-screen-card" title="历史回撤筛选（仅收盘复盘）">
        <div className="dc-screen-line">
          <span>最大回撤筛选线 {plainPercent(data.threshold)}</span>
          <span>
            当前组合累计收益 <strong>{formatPercent(data.metrics.total_return)}</strong>
          </span>
          <span>
            当前组合最大回撤 <strong>{formatDrawdown(data.metrics.max_drawdown)}</strong>
          </span>
          <Tag color={withinLine ? 'green' : 'red'}>
            {withinLine ? '在筛选线内' : '超出筛选线'}
          </Tag>
        </div>
        <div className="dc-screen-detail">
          峰值 {episode.peakDate || '—'} → 谷底 {episode.troughDate || '—'}，回撤损失 {formatMoney(episode.loss)}
          （收盘净值 {formatMoney(episode.peakEquity)} → {formatMoney(episode.troughEquity)}）。
        </div>
        <div className="dc-screen-note">
          仅按收盘价做历史筛选，不构成收益保证，也不触发自动强平；全样本结果仅在本页展示。
        </div>
        <details className="dc-warning-details">
          <summary>查看筛选限制</summary>
          最大回撤筛选线只筛查历史收盘回撤，不自动强平、不预测未来成交；并列对照均为相同账户口径的历史模拟，不作收益保证。
        </details>
      </Card>

      <Card size="small" title="预算输入（策略权重 · 非实际持仓）" className="dc-card">
        <div className="dc-budget-grid">
          {BUDGET_KEYS.map((key) => (
            <div className="dc-budget-field" key={key}>
              <label htmlFor={`budget-${key}`}>{BUDGET_LABELS[key]}</label>
              <InputNumber
                id={`budget-${key}`}
                min={0}
                max={100}
                step={5}
                value={percents[key]}
                formatter={(v) => `${v}%`}
                parser={(v) => (v ? Number(v.replace('%', '')) : 0)}
                onChange={(v) => setBudget(key, v)}
              />
            </div>
          ))}
          <div className="dc-budget-cash">
            <span>未分配现金</span>
            <strong className={cash > 0 ? 'dc-cash-ok' : cash < 0 ? 'dc-cash-warn' : 'dc-cash-neutral'}>
              {(cash * 100).toFixed(0)}%
            </strong>
            <small>{formatMoney(data.initial_cash * cash)}</small>
          </div>
        </div>
        {(formError || validation) && (
          <Alert
            type="error"
            showIcon
            message={formError || validation}
            description="预算为 0%–100% 的小数，三项合计不超过 100%；其余留存为现金。"
          />
        )}
        <div className="dc-budget-actions">
          <Button type="primary" loading={saving} disabled={!!validation} onClick={onSave}>
            保存并重跑
          </Button>
          <Typography.Text type="secondary">
            保存后按 10 万元从头重算并写入设置，刷新页面仍然有效；预算不代表实际仓位。
          </Typography.Text>
        </div>
      </Card>

      <Card size="small" title="实际目标持仓（由信号合并得出 · 非预算）" className="dc-card">
        <Table
          rowKey="symbol"
          size="small"
          dataSource={actualTargets}
          pagination={false}
          scroll={{ x: 'max-content' }}
          locale={{ emptyText: lastDay ? '期末无目标持仓' : '暂无交易日' }}
          columns={[
            {
              title: '基金',
              dataIndex: 'symbol',
              key: 'symbol',
              render: (symbol: string) => (
                <span>
                  <span className="dc-code">{symbol}</span>
                  <span className="dc-fund-name"> {data.instruments[symbol] ?? ''}</span>
                </span>
              ),
            },
            {
              title: '实际目标权重',
              dataIndex: 'target',
              key: 'target',
              align: 'right' as const,
              render: (v: number) => formatPercent(v, 1),
            },
            {
              title: '策略贡献',
              dataIndex: 'parts',
              key: 'parts',
              render: (parts: Record<string, number>) =>
                Object.entries(parts ?? {})
                  .map(([k, v]) => `${strategyName(k)} ${(v * 100).toFixed(0)}%`)
                  .join('、') || '—',
            },
          ]}
        />
        <div className="dc-chart-caption">
          此处为历史模拟期末实际目标，来自当日信号的合并结果；预算只是策略权重上限，两者不可混淆。
        </div>
      </Card>

      <Card size="small" title="历史资金曲线与回撤（历史模拟）" className="dc-card">
        <Row gutter={[12, 12]}>
          <Col xs={24} md={12}>
            <div className="dc-chart-title">资金曲线</div>
            <CurveChart points={equity} label="历史模拟资金曲线" fill />
            <div className="dc-chart-caption">历史模拟资金曲线 · 不代表未来业绩</div>
          </Col>
          <Col xs={24} md={12}>
            <div className="dc-chart-title">资金回撤曲线</div>
            <CurveChart points={drawdown} label="历史模拟回撤曲线" color="#c0483f" fill />
            <div className="dc-chart-caption">回撤为相对前期高点的非负损失幅度</div>
          </Col>
        </Row>
      </Card>

      <Card size="small" title="并列基线对照（相同账户口径）" className="dc-card">
        <Table
          rowKey="label"
          size="small"
          dataSource={comparisons}
          pagination={false}
          scroll={{ x: 'max-content' }}
          columns={[
            { title: '组合 / 基线', dataIndex: 'label', key: 'label' },
            {
              title: '累计收益',
              dataIndex: 'total_return',
              key: 'total_return',
              align: 'right' as const,
              render: (v: number) => formatPercent(v),
            },
            {
              title: '最大回撤',
              dataIndex: 'max_drawdown',
              key: 'max_drawdown',
              align: 'right' as const,
              render: (v: number) => formatDrawdown(v),
            },
            {
              title: '累计费用',
              dataIndex: 'fees',
              key: 'fees',
              align: 'right' as const,
              render: (v: number) => formatMoney(v),
            },
            {
              title: '成交笔数',
              dataIndex: 'fill_count',
              key: 'fill_count',
              align: 'right' as const,
            },
          ]}
        />
        <div className="dc-chart-caption">
          固定预算基线由服务端按相同账户口径生成，前端不生成交易、不编造结果；对照与筛选结果均不作收益保证。
        </div>
      </Card>

      <Card size="small" title="数据与规则" className="dc-card">
        <Descriptions size="small" column={{ xs: 1, sm: 2 }} bordered>
          <Descriptions.Item label="数据源">{data.source.label}</Descriptions.Item>
          <Descriptions.Item label="区间">
            {data.source.start} 至 {data.source.end}
          </Descriptions.Item>
          <Descriptions.Item label="初始资金">{formatMoney(data.initial_cash)}</Descriptions.Item>
          <Descriptions.Item label="筛查阈值">{formatPercent(data.threshold, 0)}</Descriptions.Item>
          <Descriptions.Item label="数据指纹">
            <Tooltip title={data.source.hash}>
              <span className="dc-code">{data.source.hash.slice(0, 12)}…</span>
            </Tooltip>
          </Descriptions.Item>
          <Descriptions.Item label="模式">{data.mode}</Descriptions.Item>
        </Descriptions>
        <Divider style={{ margin: '12px 0' }} orientation="left">
          策略登记
        </Divider>
        <Table
          rowKey="id"
          size="small"
          dataSource={data.registry}
          pagination={false}
          columns={[
            { title: 'ID', dataIndex: 'id', key: 'id' },
            { title: '名称', dataIndex: 'name', key: 'name' },
            { title: '规则', dataIndex: 'rule', key: 'rule' },
            { title: '修订', dataIndex: 'revision', key: 'revision' },
          ]}
          locale={{ emptyText: '暂无登记策略' }}
        />
        <Divider style={{ margin: '12px 0' }} orientation="left">
          标的
        </Divider>
        <Space wrap>
          {Object.entries(data.instruments).map(([symbol, name]) => (
            <Tag key={symbol}>
              <span className="dc-code">{symbol}</span> {name}
            </Tag>
          ))}
        </Space>
      </Card>
    </div>
  );
}
