import { useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Collapse,
  Empty,
  Form,
  InputNumber,
  Select,
  Slider,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import './ValidationExecution.css';

type Parameters = {
  initial_cash: number;
  fee_bps: number;
  slippage_bps: number;
  participation_pct: number;
  delay_sessions: number;
};
type Restriction = { orders: number; partial: number; rejected: number; unfilled_shares: number };
type Metrics = {
  final_equity: number;
  total_return: number;
  max_drawdown: number;
  fees: number;
  slippage: number;
  filled: number;
  partial: number;
  rejected: number;
  pending: number;
  superseded: number;
  constrained: number;
  below_lot: number;
  fill_ratio: number | null;
  restrictions: Record<string, Restriction>;
  peak_requested_participation_pct: number | null;
  max_accounting_residual: number;
  unfilled_share_residual: number;
};
type Daily = { date: string; nav: number; cash: number; equity: number };
type Fill = {
  date: string;
  signal_date: string;
  symbol: string;
  requested: number;
  shares: number;
  status: 'filled' | 'partial' | 'rejected';
  reference_price: number | null;
  price: number | null;
  fee: number;
  slippage: number;
  restrictions: { code: string; unfilled_shares: number }[];
  liquidity: { start: string; end: string; average_lots: number; cap_shares: number } | null;
};
type Stage = {
  id: string;
  label: string;
  days: Daily[];
  fills: Fill[];
  plans: {
    date: string;
    rounding: {
      symbol: string;
      fractional_delta: number;
      lot_delta: number;
      signed_adjustment: number;
    }[];
  }[];
  pending: { signal_date: string; symbol: string; shares: number }[];
  superseded: { signal_date: string; canceled_date: string; symbol: string; shares: number }[];
  metrics: Metrics;
};
type Capacity = Metrics & {
  initial_cash: number;
  selected: boolean;
  unlimited_volume_return: number;
  volume_drag_return: number;
};
type Baseline = {
  label: string;
  initial_cash: number;
  matched: boolean;
  receipts_compared: number;
  receipt_mismatches: number;
  max_equity_delta: number;
  max_cash_delta: number;
  metrics: { total_return: number; max_drawdown: number; fees: number };
  days: { date: string; nav: number }[];
};
type Report = {
  run_id: string;
  params: Parameters;
  stages: Stage[];
  capacity: Capacity[];
  baseline: Baseline;
  bridge: {
    steps: {
      previous: string;
      stage: string;
      label: string;
      drag_return: number;
      drag_cash: number;
    }[];
    total_drag_return: number;
    total_drag_cash: number;
    return_residual: number;
    cash_residual: number;
  };
  restriction_labels: Record<string, string>;
  evidence: {
    source: { label: string; start: string; end: string; hash: string; warnings: string[] };
    artifacts: { name: string; sha256: string }[];
    instruments: Record<string, string>;
    method: string[];
  };
};

const DEFAULTS = {
  initial_cash: 100_000,
  fee_bps: 10,
  slippage_bps: 0,
  participation_pct: 1,
  delay_sessions: 1,
};
const STATUS_LABELS = { filled: '全部成交', partial: '部分成交', rejected: '拒单' };
const STAGE_COLORS: Record<string, string> = {
  ideal: '#527397',
  next_open: '#8e53a3',
  delayed_open: '#cc7337',
  tradable: '#21846f',
  volume: '#b47c15',
  cost: '#1556c4',
  baseline: '#64748b',
};
const format = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
const money = (value: number) => format.format(value);
const pct = (value: number | null) => (value === null ? '—' : `${(value * 100).toFixed(2)}%`);
const points = (value: number) => `${value > 0 ? '+' : ''}${(value * 100).toFixed(3)} 个百分点`;
const small = (value: number) => (value === 0 ? '0' : value.toExponential(2));

function saveJson(name: string, data: unknown) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1_000);
}

function NavChart({ report }: { report: Report }) {
  const stages = [
    ...report.stages,
    { id: 'baseline', label: report.baseline.label, days: report.baseline.days },
  ];
  const days = report.stages[0].days;
  const [picked, setPicked] = useState(days.length - 1);
  const [hidden, setHidden] = useState<string[]>(['baseline']);
  const visible = stages.filter((stage) => !hidden.includes(stage.id));
  if (!days.length) return <Empty description="冻结样本没有净值记录" />;
  const allNav = visible.flatMap((stage) => stage.days.map((day) => day.nav));
  const minimum = Math.min(1, ...allNav);
  const maximum = Math.max(1, ...allNav);
  const padding = Math.max((maximum - minimum) * 0.08, 0.005);
  const low = minimum - padding;
  const high = maximum + padding;
  const x = (index: number) => 64 + (index * 806) / Math.max(days.length - 1, 1);
  const y = (nav: number) => 205 - ((nav - low) * 184) / (high - low);
  const ticks = Array.from({ length: 5 }, (_, index) => low + ((high - low) * index) / 4);
  return (
    <Card size="small" title="逐日净值">
      <div className="ve-legend" aria-label="曲线显示开关">
        {stages.map((stage) => (
          <Button
            key={stage.id}
            size="small"
            aria-pressed={!hidden.includes(stage.id)}
            disabled={visible.length === 1 && visible[0].id === stage.id}
            onClick={() =>
              setHidden((ids) =>
                ids.includes(stage.id) ? ids.filter((id) => id !== stage.id) : [...ids, stage.id],
              )
            }
          >
            <span className="ve-dot" style={{ backgroundColor: STAGE_COLORS[stage.id] }} />
            {stage.label}
          </Button>
        ))}
      </div>
      <svg
        className="ve-chart"
        viewBox="0 0 900 224"
        role="img"
        aria-label="各执行层归一化净值曲线"
      >
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1="64" x2="870" y1={y(tick)} y2={y(tick)} stroke="currentColor" opacity="0.15" />
            <text x="57" y={y(tick) + 4} textAnchor="end" fill="currentColor">
              {tick.toFixed(3)}
            </text>
          </g>
        ))}
        {visible.map((stage) => (
          <polyline
            key={stage.id}
            points={stage.days
              .map((day, index) => `${x(index).toFixed(2)},${y(day.nav).toFixed(2)}`)
              .join(' ')}
            stroke={STAGE_COLORS[stage.id]}
            strokeDasharray={stage.id === 'baseline' ? '5 4' : undefined}
            fill="none"
            strokeWidth="1.6"
            vectorEffect="non-scaling-stroke"
          />
        ))}
        <line
          x1={x(picked)}
          x2={x(picked)}
          y1="20"
          y2="206"
          stroke="currentColor"
          strokeDasharray="3 3"
          opacity="0.5"
        />
        {visible.map((stage) => (
          <circle
            key={stage.id}
            cx={x(picked)}
            cy={y(stage.days[picked].nav)}
            r="4"
            fill={STAGE_COLORS[stage.id]}
          />
        ))}
      </svg>
      <Slider
        min={0}
        max={days.length - 1}
        disabled={days.length < 2}
        value={picked}
        onChange={setPicked}
        tooltip={{ formatter: (index) => days[index ?? picked].date }}
        ariaLabelForHandle="查看指定交易日净值"
      />
      <div className="ve-chart-dates">
        <span>{days[0].date}</span>
        <span>{days[days.length - 1].date}</span>
      </div>
      <div className="ve-legend ve-readout">
        <strong>{days[picked].date}</strong>
        {visible.map((stage) => (
          <span key={stage.id}>
            {stage.label} {stage.days[picked].nav.toFixed(4)}
          </span>
        ))}
      </div>
    </Card>
  );
}

function CapacityTable({ report }: { report: Report }) {
  return (
    <Card size="small" title="资金容量" extra="相同费用与滑点">
      <Table<Capacity>
        size="small"
        rowKey="initial_cash"
        dataSource={report.capacity}
        pagination={false}
        scroll={{ x: 1030 }}
        expandable={{
          expandedRowRender: (row) => (
            <Space direction="vertical" size={4}>
              <span>
                取消量能上限后累计收益 {pct(row.unlimited_volume_return)}，量能拖累{' '}
                {points(row.volume_drag_return)}。
              </span>
              <span>
                全部成交 {row.filled} 笔，取整后无委托 {row.below_lot} 条，新信号撤单{' '}
                {row.superseded} 笔，期末待执行 {row.pending} 笔。
              </span>
              {Object.entries(row.restrictions).map(([code, value]) => (
                <span key={code}>
                  {report.restriction_labels[code]}（部分成交 {value.partial} 笔，拒单{' '}
                  {value.rejected} 笔，减少 {money(value.unfilled_shares)} 份）
                </span>
              ))}
              {!row.constrained && <span>此场景无部分成交或拒单。</span>}
            </Space>
          ),
        }}
        columns={[
          {
            title: '初始资金（元）',
            dataIndex: 'initial_cash',
            render: (v, row) => (
              <>
                {money(v)} {row.selected && <Tag color="blue">当前</Tag>}
              </>
            ),
          },
          { title: '累计收益', dataIndex: 'total_return', render: pct },
          { title: '最大回撤', dataIndex: 'max_drawdown', render: pct },
          { title: '量能拖累', dataIndex: 'volume_drag_return', render: points },
          { title: '份额成交率', dataIndex: 'fill_ratio', render: pct },
          {
            title: '最高委托参与率',
            dataIndex: 'peak_requested_participation_pct',
            render: (v) => (v === null ? '—' : `${v.toFixed(3)}%`),
          },
          { title: '受限', dataIndex: 'constrained' },
          { title: '部分成交', dataIndex: 'partial' },
          { title: '拒单', dataIndex: 'rejected' },
          { title: '费用与滑点（元）', render: (_, row) => money(row.fees + row.slippage) },
        ]}
      />
      <Typography.Paragraph className="ve-note">
        受限为部分成交与拒单之和。最高委托参与率使用开盘前 20 日平均成交量。展开各档可核对受限原因。
      </Typography.Paragraph>
    </Card>
  );
}

function FillDetails({ report }: { report: Report }) {
  const [stageId, setStageId] = useState('cost');
  const [status, setStatus] = useState<'all' | Fill['status']>('all');
  const stage =
    report.stages.find((item) => item.id === stageId) ?? report.stages[report.stages.length - 1];
  const rows = stage.fills.filter((fill) => status === 'all' || fill.status === status).reverse();
  const rounding = stage.plans
    .flatMap((plan) => plan.rounding.map((row) => ({ ...row, date: plan.date })))
    .reverse();
  const price = (value: number | null) => (value === null ? '—' : value.toFixed(4));
  return (
    <Card size="small" title="委托与成交明细">
      <div className="ve-detail-controls">
        <Select
          aria-label="执行阶段"
          value={stageId}
          onChange={setStageId}
          options={report.stages.map((item) => ({ value: item.id, label: item.label }))}
        />
        <Select
          aria-label="成交状态"
          value={status}
          onChange={setStatus}
          options={[
            { value: 'all', label: '全部状态' },
            ...Object.entries(STATUS_LABELS).map(([value, label]) => ({ value, label })),
          ]}
        />
        <span>
          全部成交 {stage.metrics.filled} · 部分成交 {stage.metrics.partial} · 拒单{' '}
          {stage.metrics.rejected}
        </span>
      </div>
      <Table<Fill>
        size="small"
        rowKey={(row) => `${row.date}/${row.signal_date}/${row.symbol}`}
        dataSource={rows}
        locale={{
          emptyText: (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此条件下无成交回执" />
          ),
        }}
        scroll={{ x: 1010 }}
        pagination={{ pageSize: 10, showSizeChanger: false }}
        columns={[
          { title: '执行日', dataIndex: 'date' },
          { title: '信号日', dataIndex: 'signal_date' },
          {
            title: '标的',
            dataIndex: 'symbol',
            render: (v) => report.evidence.instruments[v] ?? v,
          },
          {
            title: '委托／成交（份）',
            render: (_, row) => `${money(row.requested)} ／ ${money(row.shares)}`,
          },
          {
            title: '参考价／记账价',
            render: (_, row) => `${price(row.reference_price)} ／ ${price(row.price)}`,
          },
          {
            title: '费用／滑点（元）',
            render: (_, row) => `${money(row.fee)} ／ ${money(row.slippage)}`,
          },
          {
            title: '滞后量能上限（份）',
            render: (_, row) =>
              row.liquidity ? (
                <span
                  title={`${row.liquidity.start} 至 ${row.liquidity.end}，日均 ${money(row.liquidity.average_lots)} 手`}
                >
                  {money(row.liquidity.cap_shares)}
                </span>
              ) : (
                '—'
              ),
          },
          {
            title: '状态与原因',
            render: (_, row) => (
              <Space direction="vertical" size={2}>
                <Tag
                  color={
                    row.status === 'rejected' ? 'red' : row.status === 'partial' ? 'gold' : 'green'
                  }
                >
                  {STATUS_LABELS[row.status]}
                </Tag>
                {row.restrictions.map((item) => (
                  <small key={item.code}>
                    {report.restriction_labels[item.code]}（{money(item.unfilled_shares)} 份）
                  </small>
                ))}
              </Space>
            ),
          },
        ]}
      />
      <Collapse
        size="small"
        items={[
          {
            key: 'rounding',
            label: `整手调整 ${rounding.length} 条`,
            children: (
              <Table
                size="small"
                dataSource={rounding}
                rowKey={(row) => `${row.date}/${row.symbol}`}
                scroll={{ x: 560 }}
                pagination={{ pageSize: 8, showSizeChanger: false }}
                columns={[
                  { title: '信号日', dataIndex: 'date' },
                  { title: '代码', dataIndex: 'symbol' },
                  { title: '取整前（份）', dataIndex: 'fractional_delta', render: money },
                  { title: '取整后（份）', dataIndex: 'lot_delta', render: money },
                  { title: '带符号差额（份）', dataIndex: 'signed_adjustment', render: money },
                ]}
              />
            ),
          },
          {
            key: 'pending',
            label: `样本结束待执行 ${stage.pending.length} 笔`,
            children: (
              <Table
                size="small"
                dataSource={stage.pending}
                rowKey={(row) => `${row.signal_date}/${row.symbol}`}
                scroll={{ x: 430 }}
                pagination={false}
                columns={[
                  { title: '信号日', dataIndex: 'signal_date' },
                  { title: '代码', dataIndex: 'symbol' },
                  { title: '委托份额', dataIndex: 'shares', render: money },
                ]}
              />
            ),
          },
          {
            key: 'superseded',
            label: `新信号撤单 ${stage.superseded.length} 笔`,
            children: (
              <Table
                size="small"
                dataSource={stage.superseded}
                rowKey={(row) => `${row.signal_date}/${row.symbol}`}
                scroll={{ x: 560 }}
                pagination={{ pageSize: 8, showSizeChanger: false }}
                columns={[
                  { title: '原信号日', dataIndex: 'signal_date' },
                  { title: '撤单日', dataIndex: 'canceled_date' },
                  { title: '代码', dataIndex: 'symbol' },
                  { title: '原委托份额', dataIndex: 'shares', render: money },
                ]}
              />
            ),
          },
        ]}
      />
    </Card>
  );
}

function Results({ report }: { report: Report }) {
  const { baseline, bridge, evidence, params, run_id: id, stages } = report;
  const selected = stages[stages.length - 1].metrics;
  const downloadName = `execution-${id.slice(0, 12)}`;
  return (
    <>
      <div className="ve-result-header">
        <div>
          <strong>
            {evidence.source.start} 至 {evidence.source.end}
          </strong>
          <div className="ve-muted">
            本次参数　{money(params.initial_cash)} 元 · 费用 {params.fee_bps} bp · 滑点{' '}
            {params.slippage_bps} bp · 均量 {params.participation_pct}% · T+{params.delay_sessions}
          </div>
        </div>
        <Space wrap>
          <Button
            icon={<DownloadOutlined />}
            onClick={() => saveJson(`${downloadName}.json`, report)}
          >
            结果 JSON
          </Button>
          <Button
            icon={<DownloadOutlined />}
            onClick={() =>
              saveJson(`${downloadName}-evidence.json`, { run_id: id, params, evidence })
            }
          >
            证据 JSON
          </Button>
        </Space>
      </div>
      <NavChart report={report} />
      <Card size="small" title="期末拖累分解">
        <Table
          size="small"
          dataSource={bridge.steps}
          rowKey="stage"
          pagination={false}
          scroll={{ x: 650 }}
          columns={[
            {
              title: '新增执行条件',
              dataIndex: 'label',
              render: (label, item) =>
                `${stages.find((stage) => stage.id === item.previous)?.label} → ${label}`,
            },
            {
              title: '本层期末权益（元）',
              render: (_, item) =>
                money(stages.find((stage) => stage.id === item.stage)!.metrics.final_equity),
            },
            { title: '收益拖累', dataIndex: 'drag_return', render: points },
            { title: '金额影响（元）', dataIndex: 'drag_cash', render: money },
          ]}
        />
        <div className="ve-note">
          理想至完整执行共 {points(bridge.total_drag_return)}（{money(bridge.total_drag_cash)}{' '}
          元）。正值表示拖累。 净值层差残差 {small(bridge.return_residual)}，金额残差{' '}
          {small(bridge.cash_residual)} 元。 完整执行直付费用 {money(selected.fees)} 元，滑点影响{' '}
          {money(selected.slippage)} 元。
        </div>
        <div className="ve-muted">
          完整执行最大逐日账务残差 {small(selected.max_accounting_residual)} 元，委托份额残差{' '}
          {small(selected.unfilled_share_residual)} 份。
        </div>
      </Card>
      <CapacityTable report={report} />
      <FillDetails report={report} />
      <Card size="small" title="原口径与冻结证据">
        <Alert
          type={baseline.matched ? 'success' : 'warning'}
          showIcon
          message={baseline.matched ? '决策账本原口径对账通过' : '决策账本原口径存在差异'}
          description={`10 万元 · 次开 · 费用 10 bp · 前 20 日均量 1%。累计收益 ${pct(baseline.metrics.total_return)}，最大回撤 ${pct(baseline.metrics.max_drawdown)}。对照 ${baseline.receipts_compared} 笔回执，${baseline.receipt_mismatches} 笔差异。最大权益差 ${small(baseline.max_equity_delta)} 元，最大现金差 ${small(baseline.max_cash_delta)} 元。`}
        />
        <Collapse
          className="ve-note"
          size="small"
          items={[
            {
              key: 'evidence',
              label: evidence.source.label,
              children: (
                <>
                  <ul>
                    {[...evidence.source.warnings, ...evidence.method].map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                  <dl className="ve-hashes">
                    <dt>运行标识</dt>
                    <dd>{id}</dd>
                    <dt>冻结快照 SHA-256</dt>
                    <dd>{evidence.source.hash}</dd>
                    {evidence.artifacts.map((artifact) => (
                      <div key={artifact.name}>
                        <dt>{artifact.name}</dt>
                        <dd>{artifact.sha256}</dd>
                      </div>
                    ))}
                  </dl>
                </>
              ),
            },
          ]}
        />
      </Card>
    </>
  );
}

export default function ValidationExecution() {
  const [report, setReport] = useState<Report | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function run(params: Parameters) {
    active.current?.abort();
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError('');
    setReport(null);
    try {
      const response = await fetch('/api/v2/validation/execution', {
        method: 'POST',
        cache: 'no-store',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(params),
        signal: controller.signal,
      });
      const result = await response.json().catch(() => null);
      if (!response.ok || !result) {
        throw new Error(
          typeof result?.detail === 'string'
            ? result.detail
            : `执行对照请求失败（${response.status}）。`,
        );
      }
      if (!controller.signal.aborted) setReport(result);
    } catch (cause) {
      if (!controller.signal.aborted)
        setError(cause instanceof Error ? cause.message : '执行对照失败，请重试。');
    } finally {
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <section className="validation-execution" aria-label="成交与容量">
      <Card size="small" title="三只 ETF 执行对照">
        <Typography.Paragraph type="secondary">
          冻结的沪深300、中证500与国债 ETF 历史信号。轮动预算 70%，国债预算
          30%。以相同目标比较成交假设和资金规模。
        </Typography.Paragraph>
        <Form<Parameters> layout="vertical" initialValues={DEFAULTS} onFinish={run} disabled={busy}>
          <div className="ve-fields">
            <Form.Item
              name="initial_cash"
              label="初始资金（元）"
              rules={[{ required: true, message: '请输入初始资金' }]}
            >
              <InputNumber min={1_000} max={100_000_000} step={100_000} />
            </Form.Item>
            <Form.Item
              name="fee_bps"
              label="单边费用（bp）"
              rules={[{ required: true, message: '请输入费用' }]}
            >
              <InputNumber min={0} max={500} step={1} />
            </Form.Item>
            <Form.Item
              name="slippage_bps"
              label="单边滑点（bp）"
              rules={[{ required: true, message: '请输入滑点' }]}
            >
              <InputNumber min={0} max={500} step={1} />
            </Form.Item>
            <Form.Item
              name="participation_pct"
              label="滞后均量参与率（%）"
              rules={[{ required: true, message: '请输入参与率' }]}
            >
              <InputNumber min={0} max={100} step={0.1} />
            </Form.Item>
            <Form.Item
              name="delay_sessions"
              label="执行延迟（交易日）"
              rules={[{ required: true, message: '请选择执行延迟' }]}
            >
              <Select
                options={Array.from({ length: 20 }, (_, i) => ({
                  value: i + 1,
                  label: `T+${i + 1} 开盘`,
                }))}
              />
            </Form.Item>
          </div>
          <Button type="primary" htmlType="submit" loading={busy}>
            运行执行对照
          </Button>
        </Form>
      </Card>
      {error && <Alert type="error" showIcon message={error} />}
      {!report && !error && !busy && (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="运行后查看逐日净值和容量对照" />
      )}
      {report && <Results key={report.run_id} report={report} />}
    </section>
  );
}
