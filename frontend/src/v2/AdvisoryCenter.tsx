import { Workpaper } from './AdvisoryWorkpaper';
import { type PaperReference } from './workpaperLogic';
import { useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Select,
  Space,
  Spin,
  Switch,
  Table,
  Tabs,
  Tag,
  Tooltip,
  Typography,
  message,
  type TableColumnsType,
} from 'antd';
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons';
import {
  advisoryLabel,
  estimateFee,
  formatMinute,
  formatNumber,
  formatPercent,
  isTrade,
  marketLabel,
  sideLabels,
  statusLabels,
  validateExecution,
  type ExecutionDraft,
  type Side,
} from './advisoryLogic';
import { advisoryRequest, scoped, type Portfolio } from './advisoryApi';
import { MarketPanel, MarketDetails, FeishuPreview, type Diagnostics } from './AdvisoryMarket';
import './advisory.css';

type ID = string | number;
type SignalItem = {
  symbol: string;
  name: string;
  action: string;
  suggested_shares: number | null;
  position_shares?: number;
  reference_price: number | null;
  reason: string;
};
type Signal = PaperReference & {
  generated_at: string;
  kind: string;
  market_regime: string | null;
  diagnostics?: Diagnostics | null;
  title: string;
  body: string;
  items: SignalItem[];
  pending_run?: boolean;
  feishu_status: string;
  feishu_sent_at: string | null;
  feishu_code: number | string | null;
  feishu_error: string | null;
  linked_execution_count: number;
};
type Execution = Omit<ExecutionDraft, 'signal_id'> & {
  id: ID;
  signal_id: ID | null;
  edit_count: number;
};
type Holding = {
  symbol: string;
  name: string;
  shares: number;
  avg_cost: number;
  last_price: number | null;
  market_value: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  weight_pct: number;
};
type EquityPoint = { date: string; equity: number; return_pct: number; nav?: number };
type RealizedTrade = {
  execution_id: ID;
  executed_at: string;
  symbol: string;
  name: string;
  shares: number;
  sell_price: number;
  buy_cost: number;
  fee: number;
  pnl: number;
  pnl_pct: number;
};
type Performance = {
  total_equity: number;
  cash: number;
  total_return_pct: number;
  max_drawdown_pct: number;
  unrealized_pnl: number;
  realized_pnl: number;
  valuation_date: string | null;
  price_source: string | null;
  holdings: Holding[];
  equity_curve: EquityPoint[];
  realized_trades: RealizedTrade[];
};

type Overview = {
  portfolio: Portfolio;
  market_status: {
    today: string;
    is_trading_day: boolean;
    is_after_close: boolean;
    can_push_now: boolean;
    next_trading_day: string | null;
    reason: string;
    rule_description: string;
  };
  feishu: { bound: boolean; group_name: string; error: string | null };
  scheduler: { running: boolean; last_checked_at: string | null; last_result: unknown };
  latest_signal: Signal | null;
  performance: Performance;
};
type Audit = {
  id?: ID;
  edited_at?: string;
  changed_at?: string;
  created_at?: string;
  action?: string;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
};
type ModalState =
  | { type: 'execution'; draft: ExecutionDraft; id?: ID }
  | { type: 'capital' }
  | { type: 'signal'; signal: Signal }
  | { type: 'audit'; id: ID };

function signed(value: number | null | undefined, percent = false) {
  const tone = !value ? '' : value > 0 ? 'adv-up' : 'adv-down';
  return (
    <span className={tone}>
      {value && value > 0 ? '+' : ''}
      {percent ? formatPercent(value) : formatNumber(value)}
    </span>
  );
}

function numberColumn<T>(
  title: string,
  dataIndex: keyof T & string,
  display = formatNumber,
): TableColumnsType<T>[number] {
  return { title, dataIndex, align: 'right', render: (value: unknown) => display(value) };
}

function signalKind(kind: string) {
  return kind?.toLowerCase() === 'hold' ? '持仓维持' : advisoryLabel(kind);
}

function receipt(signal: Signal) {
  const color = ['sent', 'accepted'].includes(signal.feishu_status)
    ? 'success'
    : ['failed', 'rejected', 'unreachable'].includes(signal.feishu_status)
      ? 'error'
      : 'default';
  return (
    <Space wrap>
      <Tag color={color}>{advisoryLabel(signal.feishu_status)}</Tag>
      {signal.feishu_sent_at && formatMinute(signal.feishu_sent_at)}
    </Space>
  );
}

function DisabledReason({ reason, children }: { reason?: string; children: ReactNode }) {
  return reason ? (
    <Tooltip title={reason}>
      <span className="adv-tooltip-target" tabIndex={0}>
        {children}
      </span>
    </Tooltip>
  ) : (
    <>{children}</>
  );
}

function EquityChart({ points }: { points: EquityPoint[] }) {
  const [mode, setMode] = useState<'equity' | 'return'>('equity');
  const [index, setIndex] = useState<number>();
  const data = points.filter((point) =>
    Number.isFinite(mode === 'equity' ? (point.nav ?? point.equity) : point.return_pct),
  );
  if (!data.length)
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无净值数据" />;
  const values = data.map((point) =>
    mode === 'equity' ? (point.nav ?? point.equity) : point.return_pct,
  );
  const display =
    mode === 'return'
      ? formatPercent
      : (value: unknown) => formatNumber(value, data[0].nav == null ? 2 : 4);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const pad = (max - min || Math.max(Math.abs(max), 1) * 0.1) / 10;
  const low = min - pad;
  const high = max + pad;
  const x = (i: number) => 84 + (i * 674) / Math.max(1, data.length - 1);
  const y = (value: number) => 180 - ((value - low) * 156) / (high - low);
  const active = Math.min(index ?? data.length - 1, data.length - 1);
  const ticks = [high, (high + low) / 2, low];
  return (
    <div className="adv-chart">
      <div className="adv-chart-toolbar">
        <Space>
          <Button
            size="small"
            type={mode === 'equity' ? 'primary' : 'default'}
            onClick={() => setMode('equity')}
          >
            {data[0].nav == null ? '总资产' : '净值'}
          </Button>
          <Button
            size="small"
            type={mode === 'return' ? 'primary' : 'default'}
            onClick={() => setMode('return')}
          >
            累计收益率
          </Button>
        </Space>
        <span aria-live="polite">
          {data[active].date} · <strong>{display(values[active])}</strong>
        </span>
      </div>
      <svg
        viewBox="0 0 780 212"
        role="img"
        aria-label="实盘净值走势"
        onPointerMove={(event) => {
          const rect = event.currentTarget.getBoundingClientRect();
          const coordinate = ((event.clientX - rect.left) * 780) / rect.width;
          setIndex(
            Math.max(
              0,
              Math.min(data.length - 1, Math.round(((coordinate - 84) * (data.length - 1)) / 674)),
            ),
          );
        }}
      >
        {ticks.map((value) => (
          <g key={value}>
            <line x1="84" x2="758" y1={y(value)} y2={y(value)} stroke="#e1e8f1" />
            <text x="76" y={y(value) + 4} textAnchor="end">
              {display(value)}
            </text>
          </g>
        ))}
        <polyline
          points={values.map((value, i) => `${x(i)},${y(value)}`).join(' ')}
          fill="none"
          stroke="#285fa8"
          strokeWidth="2.5"
        />
        <line
          x1={x(active)}
          x2={x(active)}
          y1="24"
          y2="180"
          stroke="#94abc6"
          strokeDasharray="4 4"
        />
        <circle cx={x(active)} cy={y(values[active])} r="4" fill="#285fa8" stroke="white" />
        <text x="84" y="202">
          {data[0].date}
        </text>
        {data.length > 1 && (
          <text x="758" y="202" textAnchor="end">
            {data[data.length - 1].date}
          </text>
        )}
      </svg>
      {data.length > 1 && (
        <input
          type="range"
          aria-label="选择曲线日期"
          min="0"
          max={data.length - 1}
          value={active}
          onChange={(event) => setIndex(Number(event.currentTarget.value))}
        />
      )}
    </div>
  );
}

const holdingColumns: TableColumnsType<Holding> = [
  { title: '代码', dataIndex: 'symbol' },
  { title: '名称', dataIndex: 'name' },
  numberColumn('持仓股数', 'shares', (value) => formatNumber(value, 0)),
  numberColumn('加权成本价', 'avg_cost', (value) => formatNumber(value, 4)),
  numberColumn('参考现价', 'last_price'),
  numberColumn('持仓市值', 'market_value'),
  {
    title: '浮动盈亏（元）',
    dataIndex: 'unrealized_pnl',
    align: 'right',
    render: (value) => signed(value),
  },
  {
    title: '浮动盈亏（%）',
    dataIndex: 'unrealized_pnl_pct',
    align: 'right',
    render: (value) => signed(value, true),
  },
  numberColumn('仓位占比', 'weight_pct', formatPercent),
];

const realizedColumns: TableColumnsType<RealizedTrade> = [
  { title: '平仓时间', dataIndex: 'executed_at', render: formatMinute },
  { title: '代码', dataIndex: 'symbol' },
  { title: '名称', dataIndex: 'name' },
  numberColumn('卖出股数', 'shares', (value) => formatNumber(value, 0)),
  numberColumn('卖出均价', 'sell_price'),
  numberColumn('每股持仓成本', 'buy_cost'),
  numberColumn('税费', 'fee'),
  { title: '已实现盈亏', dataIndex: 'pnl', align: 'right', render: (value) => signed(value) },
  {
    title: '已实现盈亏（%）',
    dataIndex: 'pnl_pct',
    align: 'right',
    render: (value) => signed(value, true),
  },
];

function ExecutionEditor({
  draft,
  signals,
  busy,
  onSave,
}: {
  draft: ExecutionDraft;
  signals: Signal[];
  busy: boolean;
  onSave: (draft: ExecutionDraft) => void;
}) {
  const [form] = Form.useForm<ExecutionDraft>();
  const [error, setError] = useState('');
  const values = Form.useWatch([], form) ?? draft;
  const trade = isTrade(values.side);
  const skipped = values.execution_status === 'SKIPPED';
  const linkOptions = signals.map((signal) => ({
    value: String(signal.id),
    label: `${signal.trade_date} · ${signal.title}`,
  }));
  if (draft.signal_id && !linkOptions.some((option) => option.value === draft.signal_id)) {
    linkOptions.push({ value: draft.signal_id, label: '建议 ' + draft.signal_id });
  }
  return (
    <Form
      form={form}
      layout="vertical"
      initialValues={draft}
      disabled={busy}
      onFinish={(value) => {
        const error = validateExecution(value);
        setError(error ?? '');
        if (!error) onSave(value);
      }}
    >
      {error && <Alert type="error" showIcon message={error} className="adv-form-error" />}
      <div className="adv-form-grid">
        <Form.Item name="executed_at" label="成交时间（北京时间）" required>
          <Input type="datetime-local" step="60" />
        </Form.Item>
        <Form.Item name="side" label="方向" required>
          <Select
            options={Object.entries(sideLabels).map(([value, label]) => ({ value, label }))}
            onChange={(value) => {
              if (!isTrade(value)) form.setFieldValue('execution_status', 'FILLED');
            }}
          />
        </Form.Item>
        {(trade || values.side === 'DIVIDEND') && (
          <>
            <Form.Item name="symbol" label="标的代码" required={trade}>
              <Input />
            </Form.Item>
            <Form.Item name="name" label="标的名称">
              <Input />
            </Form.Item>
          </>
        )}
        {trade ? (
          <>
            <Form.Item
              name="price"
              label={skipped ? '建议参考价（元）' : '实际成交均价（元）'}
              required
            >
              <InputNumber min={0} step={0.01} />
            </Form.Item>
            <Form.Item name="shares" label={skipped ? '建议股数' : '股数'} required>
              <InputNumber min={0} step={1} />
            </Form.Item>
          </>
        ) : (
          <Form.Item name="amount" label="金额（元）" required>
            <InputNumber min={0} step={0.01} />
          </Form.Item>
        )}
        <Form.Item
          name="fee"
          label="税费（元）"
          extra={
            trade && !skipped && values.fee == null && values.price && values.shares
              ? `留空自动计算 · 预估 ¥${formatNumber(estimateFee(values.side, values.price, values.shares, values.executed_at, values.symbol))}`
              : '留空由系统计算'
          }
        >
          <InputNumber min={0} step={0.01} disabled={skipped || busy} />
        </Form.Item>
        <Form.Item name="execution_status" label="状态">
          <Select
            options={Object.entries(statusLabels)
              .filter(([value]) => trade || value === 'FILLED')
              .map(([value, label]) => ({ value, label }))}
          />
        </Form.Item>
      </div>
      <Form.Item name="signal_id" label="关联投资建议">
        <Select allowClear showSearch optionFilterProp="label" options={linkOptions} />
      </Form.Item>
      <Form.Item name="note" label="备注">
        <Input.TextArea rows={2} />
      </Form.Item>
      <div className="adv-form-submit">
        <Button htmlType="submit" type="primary" loading={busy}>
          保存记录
        </Button>
      </div>
    </Form>
  );
}

function ExecutionAudit({ id, portfolioId }: { id: ID; portfolioId: string }) {
  const [entries, setEntries] = useState<Audit[]>();
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    advisoryRequest<Audit[]>(
      scoped(`/executions/${encodeURIComponent(id)}/history`, portfolioId),
      'GET',
      undefined,
      controller.signal,
    )
      .then(setEntries)
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [id, portfolioId]);
  if (error) return <Alert type="error" message={error} showIcon />;
  if (!entries) return <Spin />;
  if (!entries.length)
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无修改留痕" />;
  const fieldLabels: Record<string, string> = {
    executed_at: '成交时间',
    side: '方向',
    symbol: '代码',
    name: '名称',
    price: '成交均价',
    shares: '股数',
    amount: '金额',
    fee: '税费',
    execution_status: '状态',
    note: '备注',
    signal_id: '关联建议',
  };
  const showValue = (field: string, value: unknown) => {
    if (value == null || value === '') return '—';
    if (field === 'executed_at') return formatMinute(String(value));
    if (field === 'side' || field === 'execution_status') return advisoryLabel(String(value));
    return typeof value === 'object' ? JSON.stringify(value) : String(value);
  };
  return (
    <Space direction="vertical" className="adv-stack">
      {entries.map((entry, index) => {
        const fields = Object.keys(fieldLabels).filter(
          (field) => entry.before?.[field] !== entry.after?.[field],
        );
        return (
          <Card
            size="small"
            key={entry.id ?? index}
            title={formatMinute(entry.edited_at ?? entry.changed_at ?? entry.created_at)}
            extra={entry.action}
          >
            {fields.length ? (
              <Table
                size="small"
                pagination={false}
                rowKey="key"
                dataSource={fields.map((field) => ({
                  key: field,
                  name: fieldLabels[field],
                  before: showValue(field, entry.before?.[field]),
                  after: showValue(field, entry.after?.[field]),
                }))}
                columns={[
                  { title: '字段', dataIndex: 'name' },
                  { title: '修改前', dataIndex: 'before' },
                  { title: '修改后', dataIndex: 'after' },
                ]}
              />
            ) : (
              <pre className="adv-raw">{JSON.stringify(entry, null, 2)}</pre>
            )}
          </Card>
        );
      })}
    </Space>
  );
}

export default function AdvisoryCenter({
  portfolioId,
  onChange,
}: {
  portfolioId: string;
  onChange: () => void;
}) {
  const [overview, setOverview] = useState<Overview>();
  const [signals, setSignals] = useState<Signal[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [modal, setModal] = useState<ModalState>();
  const [tab, setTab] = useState('advice');
  const [query, setQuery] = useState('');
  const [refreshData, setRefreshData] = useState(false);
  const [pushTimeDraft, setPushTimeDraft] = useState<string>();
  const locked = useRef(false);

  async function load(signal?: AbortSignal) {
    const [overview, signals, executions] = await Promise.all([
      advisoryRequest<Overview>(scoped('/overview', portfolioId), 'GET', undefined, signal),
      advisoryRequest<Signal[]>(scoped('/signals?limit=50', portfolioId), 'GET', undefined, signal),
      advisoryRequest<Execution[]>(scoped('/executions', portfolioId), 'GET', undefined, signal),
    ]);
    if (!signal?.aborted) {
      setOverview(overview);
      setSignals(signals);
      setExecutions(executions);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal)
      .catch((failure: Error) => {
        if (!controller.signal.aborted) setError(failure.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, []);

  async function act(operation: () => Promise<void>) {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError('');
    try {
      await operation();
      onChange();
    } catch (failure) {
      const detail = failure instanceof Error ? failure.message : String(failure);
      setError(detail);
      void message.error(detail);
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }

  if (!overview) {
    return (
      <section className="adv-center">
        <h1>正在读取策略跟踪记录</h1>
        {loading ? (
          <Spin tip="正在加载投资建议与实盘数据">
            <div className="adv-loading" />
          </Spin>
        ) : (
          <Alert
            type="error"
            showIcon
            message={error || '无法加载投资建议与实盘数据'}
            action={
              <Button loading={busy} onClick={() => void act(() => load())}>
                重试
              </Button>
            }
          />
        )}
      </section>
    );
  }

  const { portfolio, performance, market_status: market, feishu, latest_signal: latest } = overview;
  const isSnapshot = portfolio.tracking_mode === 'snapshot';
  const observation = latest?.diagnostics ? latest : signals.find((s) => s.diagnostics);
  const marketReason = market.can_push_now
    ? undefined
    : market.reason || marketLabel(market.is_trading_day, market.is_after_close);
  const pushReason = marketReason ?? (feishu.bound ? undefined : feishu.error || '飞书群未绑定');

  const changePortfolio = (patch: Partial<Portfolio>) =>
    act(async () => {
      const updated = await advisoryRequest<Portfolio>('/portfolio', 'PATCH', {
        ...patch,
        portfolio_id: portfolioId,
      });
      setOverview((current) => current && { ...current, portfolio: updated });
      if (patch.push_time) setPushTimeDraft(undefined);
      setModal(undefined);
      void message.success('设置已保存');
      await load();
    });

  const run = (send_feishu: boolean) =>
    act(async () => {
      const signal = await advisoryRequest<Signal>('/signals/run', 'POST', {
        portfolio_id: portfolio.id,
        send_feishu,
        refresh_data: refreshData,
      });
      setRefreshData(false);
      setTab('advice');
      setModal({ type: 'signal', signal });
      await load();
    });

  const push = (signal: Signal) =>
    act(async () => {
      const updated = await advisoryRequest<Signal>(
        scoped(`/signals/${encodeURIComponent(signal.id)}/push`, portfolioId),
        'POST',
      );
      setModal({ type: 'signal', signal: updated });
      await load();
    });

  function openEditor(signal?: Signal, item?: SignalItem) {
    const side = item?.action.toUpperCase();
    setModal({
      type: 'execution',
      draft: {
        executed_at: formatMinute(new Date().toISOString()).replace(' ', 'T'),
        side: isTrade(side) ? (side as Side) : 'BUY',
        execution_status: item && !isTrade(side) ? 'SKIPPED' : 'FILLED',
        signal_id: signal ? String(signal.id) : undefined,
        symbol: item?.symbol,
        name: item?.name,
        price: item?.reference_price,
        shares: item?.suggested_shares,
      },
    });
  }

  function editExecution(record: Execution) {
    const {
      executed_at,
      side,
      execution_status,
      signal_id,
      symbol,
      name,
      price,
      shares,
      amount,
      fee,
      note,
    } = record;
    setModal({
      type: 'execution',
      id: record.id,
      draft: {
        executed_at: formatMinute(executed_at).replace(' ', 'T'),
        side,
        execution_status: execution_status.toUpperCase() as ExecutionDraft['execution_status'],
        signal_id: signal_id == null ? undefined : String(signal_id),
        symbol,
        name,
        price,
        shares,
        amount,
        fee,
        note,
      },
    });
  }

  function saveExecution(draft: ExecutionDraft, id?: ID) {
    return act(async () => {
      const trade = isTrade(draft.side);
      const skipped = draft.execution_status === 'SKIPPED';
      const body = {
        portfolio_id: portfolioId,
        signal_id: draft.signal_id
          ? (signals.find((signal) => String(signal.id) === draft.signal_id)?.id ??
            executions.find((execution) => String(execution.signal_id) === draft.signal_id)
              ?.signal_id ??
            draft.signal_id)
          : null,
        executed_at: draft.executed_at + ':00+08:00',
        side: draft.side,
        execution_status: draft.execution_status,
        symbol:
          trade || draft.side === 'DIVIDEND' ? draft.symbol?.trim().toUpperCase() || null : null,
        name: trade || draft.side === 'DIVIDEND' ? draft.name?.trim() || null : null,
        price: trade ? draft.price : null,
        shares: trade ? draft.shares : null,
        amount: trade ? null : draft.amount,
        fee: skipped ? null : (draft.fee ?? null),
        note: draft.note ?? '',
      };
      const result = await advisoryRequest<{ execution: Execution; performance: Performance }>(
        id == null ? '/executions' : '/executions/' + encodeURIComponent(id),
        id == null ? 'POST' : 'PUT',
        body,
      );
      setOverview((current) => current && { ...current, performance: result.performance });
      setExecutions((current) => [
        result.execution,
        ...current.filter((item) => item.id !== result.execution.id),
      ]);
      setModal(undefined);
      setTab('ledger');
      void message.success('账本已保存');
      await load();
    });
  }

  function deleteExecution(id: ID) {
    return act(async () => {
      const result = await advisoryRequest<{ deleted: boolean; performance: Performance }>(
        scoped('/executions/' + encodeURIComponent(id), portfolioId),
        'DELETE',
      );
      setOverview((current) => current && { ...current, performance: result.performance });
      setExecutions((current) => current.filter((record) => record.id !== id));
      void message.success('记录已删除');
      await load();
    });
  }

  function signalPushReason(signal: Signal) {
    if (pushReason) return pushReason;
    if (
      signal.trade_date !== market.today ||
      formatMinute(signal.generated_at).slice(11) < '15:00'
    ) {
      return '仅允许推送当日收盘后生成的投资建议';
    }
    if (latest && latest.id !== signal.id) return '请使用当天最新一次核验记录';
    if (signal.feishu_status === 'suppressed') return '当日已有飞书回执，无需重复发送';
    if (signal.pending_run) return '等待模拟回测完成后重新生成建议';
    if (['sent', 'accepted'].includes(signal.feishu_status)) return '此建议已送达飞书';
    if (['sending', 'unknown'].includes(signal.feishu_status)) return '此建议正在推送或回执待核实';
    return undefined;
  }

  const signalColumns: TableColumnsType<Signal> = [
    { title: '交易日', dataIndex: 'trade_date' },
    {
      title: '投资建议',
      render: (_, signal) => (
        <Button
          type="link"
          className="adv-text-button"
          onClick={() => setModal({ type: 'signal', signal })}
        >
          {signal.title}
        </Button>
      ),
    },
    { title: '类型', dataIndex: 'kind', render: signalKind },
    { title: '飞书送达', render: (_, signal) => receipt(signal) },
    { title: '回执码', dataIndex: 'feishu_code', render: (value) => value ?? '—' },
    { title: '关联成交', dataIndex: 'linked_execution_count', align: 'right' },
    {
      title: '操作',
      render: (_, signal) => {
        const reason = signalPushReason(signal);
        return (
          <DisabledReason reason={reason}>
            <Button size="small" disabled={busy || !!reason} onClick={() => void push(signal)}>
              补发到飞书
            </Button>
          </DisabledReason>
        );
      },
    },
  ];
  const itemColumns: TableColumnsType<SignalItem> = [
    { title: '代码', dataIndex: 'symbol' },
    { title: '名称', dataIndex: 'name' },
    {
      title: '建议',
      dataIndex: 'action',
      render: (action) => (
        <Tag color={action === 'BUY' ? 'red' : action === 'SELL' ? 'green' : 'blue'}>
          {advisoryLabel(action)}
        </Tag>
      ),
    },
    isSnapshot
      ? numberColumn('持仓股数', 'position_shares', (value) => formatNumber(value, 0))
      : numberColumn('建议股数', 'suggested_shares', (value) => formatNumber(value, 0)),
    numberColumn('参考价', 'reference_price'),
    { title: '依据', dataIndex: 'reason' },
    {
      title: '操作',
      render: (_, item) =>
        item.action === 'POSITION' ? (
          '—'
        ) : (
          <Button size="small" disabled={busy} onClick={() => latest && openEditor(latest, item)}>
            补录成交
          </Button>
        ),
    },
  ];
  const executionColumns: TableColumnsType<Execution> = [
    { title: '成交时间', dataIndex: 'executed_at', render: formatMinute },
    { title: '方向', dataIndex: 'side', render: advisoryLabel },
    {
      title: '标的',
      render: (_, record) => [record.symbol, record.name].filter(Boolean).join(' · ') || '—',
    },
    numberColumn('实际成交均价', 'price', (value) => formatNumber(value, 4)),
    numberColumn('股数', 'shares', (value) => formatNumber(value, 0)),
    {
      title: '金额',
      align: 'right',
      render: (_, record) =>
        formatNumber(
          isTrade(record.side)
            ? record.execution_status.toUpperCase() === 'SKIPPED' ||
              record.price == null ||
              record.shares == null
              ? null
              : record.price * record.shares
            : record.amount,
        ),
    },
    numberColumn('税费', 'fee'),
    {
      title: '状态',
      dataIndex: 'execution_status',
      render: (status) => <Tag>{advisoryLabel(status)}</Tag>,
    },
    { title: '备注', dataIndex: 'note', ellipsis: true, width: 140 },
    { title: '修改次数', dataIndex: 'edit_count', align: 'right' },
    {
      title: '操作',
      width: 190,
      render: (_, record) => (
        <Space size={4}>
          <Button size="small" type="link" disabled={busy} onClick={() => editExecution(record)}>
            编辑
          </Button>
          <Button
            size="small"
            type="link"
            onClick={() => setModal({ type: 'audit', id: record.id })}
          >
            修改留痕
          </Button>
          <Popconfirm
            title="删除这笔记录？"
            description="保存后将重新计算实盘持仓与收益。"
            okText="删除"
            okButtonProps={{ danger: true }}
            onConfirm={() => deleteExecution(record.id)}
          >
            <Button size="small" type="link" danger disabled={busy}>
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ];
  const search = query.trim().toLocaleLowerCase();
  const history = signals.filter(
    (signal) =>
      !search ||
      [
        signal.trade_date,
        signal.title,
        signal.body,
        signal.feishu_code,
        advisoryLabel(signal.feishu_status),
        ...signal.items.map((item) => `${item.symbol} ${item.name}`),
      ]
        .join(' ')
        .toLocaleLowerCase()
        .includes(search),
  );
  const kpis = [
    ['实盘总资产', '¥' + formatNumber(performance.total_equity)],
    ['可用现金', '¥' + formatNumber(performance.cash)],
    ['累计收益率', signed(performance.total_return_pct, true)],
    ['浮动盈亏（元）', signed(performance.unrealized_pnl)],
    ['已实现盈亏（元）', signed(performance.realized_pnl)],
    ['最大回撤', formatPercent(performance.max_drawdown_pct)],
  ] as const;

  return (
    <section className="adv-center">
      <div className="adv-heading">
        <div>
          <h1>{portfolio.name}</h1>
          <Space size={4} wrap>
            <Tag color="blue">模拟仓 · 未接入券商</Tag>
            <Tag>跟踪 v{portfolio.revision_number}</Tag>
            {latest && (
              <Button
                type="link"
                size="small"
                onClick={() => setModal({ type: 'signal', signal: latest })}
              >
                飞书卡片预览
              </Button>
            )}
          </Space>
        </div>
        <Space wrap>
          <Button icon={<ReloadOutlined />} loading={busy} onClick={() => void act(() => load())}>
            刷新
          </Button>
          <Button
            type="primary"
            icon={<PlusOutlined />}
            disabled={busy}
            onClick={() => openEditor()}
          >
            补录成交 / 资金
          </Button>
        </Space>
      </div>
      {error && (
        <Alert showIcon type="error" message={error} closable onClose={() => setError('')} />
      )}
      {observation && !isSnapshot && (
        <Workpaper
          key={observation.id}
          signal={observation}
          portfolioId={portfolioId}
          historical={observation.id !== latest?.id || observation.trade_date !== market.today}
        />
      )}
      {observation?.diagnostics && !isSnapshot && (
        <MarketPanel
          signal={observation}
          portfolioId={portfolioId}
          data={observation.diagnostics}
          historical={observation.id !== latest?.id || observation.trade_date !== market.today}
        />
      )}
      {isSnapshot && (
        <Alert
          type="info"
          showIcon
          message="持仓快照模式"
          description="独立记录成交与资金。刷新时只读取跟踪版本当天盘后核验的日频回测，展示收盘持仓，不推断买卖。需要运行时请前往策略工作台。"
        />
      )}
      <Card size="small" className="adv-rules">
        <div className="adv-rules-status">
          <Tag color={market.can_push_now ? 'blue' : 'default'}>
            {marketLabel(market.is_trading_day, market.is_after_close)}
          </Tag>
          <Tooltip title={feishu.error}>
            <Tag color={feishu.bound ? 'success' : 'warning'}>
              飞书群：{feishu.group_name || '投资建议'} · {feishu.bound ? '已绑定' : '未绑定'}
            </Tag>
          </Tooltip>
          {market.next_trading_day && <span>下个交易日 {market.next_trading_day}</span>}
        </div>
        <p>
          仅正常交易日盘后推送，非交易日不推送
          {market.rule_description &&
            market.rule_description !== '仅正常交易日盘后推送，非交易日不推送' && (
              <span> · {market.rule_description}</span>
            )}
        </p>
        <div className="adv-controls">
          <label className="adv-control">
            自动盘后推送{' '}
            <Switch
              size="small"
              disabled={busy}
              checked={portfolio.auto_push_enabled}
              onChange={(auto_push_enabled) => void changePortfolio({ auto_push_enabled })}
            />
          </label>
          <label className="adv-control">
            推送时间{' '}
            <Input
              type="time"
              min="15:00"
              max="23:30"
              value={pushTimeDraft ?? portfolio.push_time.slice(0, 5)}
              disabled={busy}
              onChange={(event) => setPushTimeDraft(event.target.value)}
            />
          </label>
          {pushTimeDraft && pushTimeDraft !== portfolio.push_time.slice(0, 5) && (
            <Button
              disabled={busy}
              onClick={() => {
                if (pushTimeDraft < '15:00' || pushTimeDraft > '23:30') {
                  void message.error('推送时间须在 15:00 至 23:30 之间');
                  return;
                }
                void changePortfolio({ push_time: pushTimeDraft });
              }}
            >
              保存时间
            </Button>
          )}
          {!isSnapshot && (
            <Checkbox
              disabled={busy}
              checked={refreshData}
              onChange={(event) => setRefreshData(event.target.checked)}
            >
              刷新核验数据
            </Checkbox>
          )}
          <Button disabled={busy} onClick={() => void run(false)}>
            {isSnapshot ? '读取模拟快照' : '盘后核验预览'}
          </Button>
          <DisabledReason reason={pushReason}>
            <Button disabled={busy || !!pushReason} onClick={() => void run(true)}>
              核验并推送飞书
            </Button>
          </DisabledReason>
          <Button disabled={busy} onClick={() => setModal({ type: 'capital' })}>
            设置初始资金
          </Button>
        </div>
        <Typography.Text type="secondary">
          手工账本初始资金 ¥{formatNumber(portfolio.initial_cash)} · 调度器
          {overview.scheduler.running ? '运行中' : '未运行'}
          {overview.scheduler.last_checked_at &&
            ` · 最近检查 ${formatMinute(overview.scheduler.last_checked_at)}`}
        </Typography.Text>
      </Card>
      <h2>手工实盘账本</h2>
      <div className="adv-kpis">
        {kpis.map(([label, value]) => (
          <div className="adv-kpi" key={label}>
            <span>{label}</span>
            <strong>{value}</strong>
          </div>
        ))}
      </div>
      <div className="adv-valuation">
        <Tag>估值基准日 {performance.valuation_date ?? '—'}</Tag>
        <Tag>价格来源 {advisoryLabel(performance.price_source)}</Tag>
      </div>

      <Card className="adv-content" size="small">
        <Tabs
          activeKey={tab}
          onChange={setTab}
          items={[
            {
              key: 'advice',
              label: '最新建议与飞书留痕',
              children: (
                <div className="adv-stack">
                  {latest ? (
                    <div className="adv-signal">
                      <div className="adv-panel-heading">
                        <div>
                          <h2>{latest.title}</h2>
                          <span>
                            {latest.trade_date} · 生成于 {formatMinute(latest.generated_at)}
                          </span>
                        </div>
                        <Space wrap>
                          {latest.market_regime && (
                            <Tag color="geekblue">
                              市场温度 {advisoryLabel(latest.market_regime)}
                            </Tag>
                          )}
                          <Tag>{signalKind(latest.kind)}</Tag>
                          {receipt(latest)}
                          <Button
                            size="small"
                            onClick={() => setModal({ type: 'signal', signal: latest })}
                          >
                            预览与详情
                          </Button>
                        </Space>
                      </div>
                      {latest.feishu_error && (
                        <Alert showIcon type="warning" message={latest.feishu_error} />
                      )}
                      {latest.kind === 'warning' ? (
                        <Alert
                          type="warning"
                          showIcon
                          message={latest.pending_run ? '核验中' : '暂无正式操作建议'}
                          description={<div style={{ whiteSpace: 'pre-line' }}>{latest.body}</div>}
                        />
                      ) : (
                        <Table
                          rowKey={(item) => item.symbol + ':' + item.action}
                          size="small"
                          scroll={{ x: 760 }}
                          dataSource={latest.items}
                          columns={itemColumns}
                          pagination={false}
                          locale={{ emptyText: isSnapshot ? '收盘空仓' : '本次建议没有标的明细' }}
                        />
                      )}
                    </div>
                  ) : (
                    <Empty
                      image={Empty.PRESENTED_IMAGE_SIMPLE}
                      description="暂无投资建议，可运行盘后核验预览"
                    />
                  )}
                  <div className="adv-panel-heading">
                    <h2>历史建议与飞书推送留痕</h2>
                    <Input.Search
                      allowClear
                      aria-label="搜索历史建议"
                      placeholder="搜索日期、标的、建议原文或回执码"
                      value={query}
                      onChange={(event) => setQuery(event.target.value)}
                    />
                  </div>
                  <Table
                    rowKey="id"
                    size="small"
                    scroll={{ x: 810 }}
                    dataSource={history}
                    columns={signalColumns}
                    pagination={{ pageSize: 8, hideOnSinglePage: true }}
                    locale={{ emptyText: '暂无匹配的投资建议' }}
                  />
                </div>
              ),
            },
            {
              key: 'holdings',
              label: '实盘持仓与成本',
              children: (
                <Table
                  rowKey="symbol"
                  size="small"
                  scroll={{ x: 860 }}
                  columns={holdingColumns}
                  dataSource={performance.holdings}
                  pagination={false}
                  locale={{ emptyText: '暂无实盘持仓，补录成交后将在此显示' }}
                />
              ),
            },
            {
              key: 'ledger',
              label: '实盘成交账本',
              children: (
                <Table
                  rowKey="id"
                  size="small"
                  scroll={{ x: 1220 }}
                  columns={executionColumns}
                  dataSource={executions}
                  pagination={{ pageSize: 10, hideOnSinglePage: true }}
                  locale={{ emptyText: '暂无成交或资金记录' }}
                />
              ),
            },
            {
              key: 'returns',
              label: '净值走势与平仓盈亏',
              children: (
                <div className="adv-stack">
                  <EquityChart points={performance.equity_curve} />
                  <h2>平仓盈亏明细</h2>
                  <Table
                    size="small"
                    rowKey="execution_id"
                    scroll={{ x: 690 }}
                    columns={realizedColumns}
                    dataSource={performance.realized_trades}
                    pagination={{ pageSize: 10, hideOnSinglePage: true }}
                    locale={{ emptyText: '暂无平仓记录' }}
                  />
                </div>
              ),
            },
          ]}
        />
      </Card>

      {modal?.type === 'execution' && (
        <Modal
          open
          title={modal.id == null ? '补录成交 / 资金' : '编辑成交 / 资金'}
          footer={null}
          onCancel={() => setModal(undefined)}
          closable={!busy}
          maskClosable={!busy}
          keyboard={!busy}
          width={640}
        >
          <ExecutionEditor
            draft={modal.draft}
            signals={signals}
            busy={busy}
            onSave={(draft) => void saveExecution(draft, modal.id)}
          />
        </Modal>
      )}
      {modal?.type === 'capital' && (
        <Modal
          open
          title="设置初始资金"
          footer={null}
          onCancel={() => setModal(undefined)}
          closable={!busy}
          maskClosable={!busy}
          keyboard={!busy}
        >
          <Form
            layout="vertical"
            initialValues={{ initial_cash: portfolio.initial_cash }}
            onFinish={({ initial_cash }) => void changePortfolio({ initial_cash })}
          >
            <Form.Item
              name="initial_cash"
              label="初始资金（元）"
              rules={[{ required: true, type: 'number', min: 0, message: '请输入非负的初始资金' }]}
            >
              <InputNumber min={0} step={1000} style={{ width: '100%' }} disabled={busy} />
            </Form.Item>
            <div className="adv-form-submit">
              <Button type="primary" htmlType="submit" loading={busy}>
                保存设置
              </Button>
            </div>
          </Form>
        </Modal>
      )}
      {modal?.type === 'signal' && (
        <Modal
          open
          title={modal.signal.title}
          className="adv-signal-modal"
          onCancel={() => setModal(undefined)}
          footer={null}
          width={760}
        >
          <Space wrap className="adv-receipt">
            <span>交易日 {modal.signal.trade_date}</span>
            {receipt(modal.signal)}
            <span>回执码 {modal.signal.feishu_code ?? '—'}</span>
            <span>关联成交 {modal.signal.linked_execution_count ?? 0}</span>
          </Space>
          {modal.signal.feishu_error && (
            <Alert type="warning" showIcon message={modal.signal.feishu_error} />
          )}
          <FeishuPreview
            key={`feishu-${modal.signal.id}`}
            signalId={modal.signal.id}
            portfolioId={portfolioId}
          />
          <details className="adv-source">
            <summary>查看原始正文</summary>
            <pre className="adv-raw">{modal.signal.body}</pre>
          </details>
          {modal.signal.diagnostics && (
            <Workpaper
              key={`workpaper-${modal.signal.id}`}
              signal={modal.signal}
              portfolioId={portfolioId}
              compact
              historical={
                modal.signal.id !== latest?.id || modal.signal.trade_date !== market.today
              }
            />
          )}
          {modal.signal.diagnostics && (
              <MarketDetails
                key={modal.signal.id}
                signal={modal.signal}
                portfolioId={portfolioId}
                data={modal.signal.diagnostics}
                historical={modal.signal.id !== latest?.id || modal.signal.trade_date !== market.today}
              />
          )}
        </Modal>
      )}
      {modal?.type === 'audit' && (
        <Modal
          open
          title="成交记录修改留痕"
          onCancel={() => setModal(undefined)}
          footer={null}
          width={760}
        >
          <ExecutionAudit key={modal.id} id={modal.id} portfolioId={portfolioId} />
        </Modal>
      )}
    </section>
  );
}
