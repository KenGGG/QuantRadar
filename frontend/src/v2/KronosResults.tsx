import { useEffect, useState } from 'react';
import KronosTraining, { type Training } from './KronosTraining';
import type { Repair, RepairProgress, Stability } from './KronosRepair';
import {
  Alert,
  Button,
  Descriptions,
  Empty,
  Select,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
type Point = {
  date: string;
  nav: number;
  benchmark: number;
  cash: number;
  units: number;
  position_held: number;
};
type Account = {
  summary: {
    total_return: number;
    annual_return: number;
    max_drawdown: number;
    benchmark_return: number;
    excess_return: number;
    closed_trades: number;
    exposure: number;
    cost_bps_each_side: number;
    open_position: unknown;
  };
  daily: Point[];
  trades: Record<string, unknown>[];
  fills: Record<string, unknown>[];
};
type Prediction = {
  as_of?: string;
  generated_at?: string;
  signal_date: string;
  target_date: string;
  predicted_close: number;
  actual_close: number;
  anchor_close: number;
};
type Metric = {
  horizon: number;
  observations: number;
  price_spearman: number | null;
  price_mae: number;
  return_spearman: number | null;
  return_mae: number;
  direction_accuracy: number;
};
type Variant = {
  id: string;
  label: string;
  metrics: Metric[];
  predictions: Prediction[];
  accounts: Account[];
};
type Result = {
  base_environment?: unknown;
  legacy_base_environment?: unknown;
  legacy_trained_environment?: unknown;
  revision?: string;
  inference_repair?: Repair;
  repair_progress?: RepairProgress;
  seed_stability?: Stability;
  naive_baseline?: { metrics: Metric[] };
  diagnostic_rolling250?: unknown;
  legacy_trained_rolling_selection?: unknown;
  legacy_base_rolling_selection?: unknown;
  legacy_trained_protocol?: { assumptions: string[] };
  legacy_base_protocol?: { assumptions: string[] };
  evaluation_progress?: {
    stage: string;
    variant?: string;
    completed?: number;
    total?: number;
    error?: string;
  };
  training?: Training;
  full_pipeline_executed?: boolean;
  trained_audit?: {
    passed: boolean;
    checked_monthly_candidates: number;
    reconciled_accounts: number;
  };
  trained_rolling_selection?: unknown;
  trained_environment?: unknown;
  trained_protocol?: { assumptions: string[] };
  parser_repair?: {
    passed: boolean;
    matched_quote_rows: number;
    ohlc_max_error: number;
    volume_max_error_shares: number;
    amount_max_error_yuan: number;
  };
  replication_status?: {
    full_pipeline_executed: boolean;
    reported_return: number;
    reported_annual_excess: number;
    reason: string;
    comparison_caution: string;
  };
  status: string;
  full_reproduction: boolean;
  variants: Variant[];
  offline_inspection?: { total: number; readable: number; has_training_and_validation: number };
  hardware_benchmark?: { gpu_seconds: number; cpu_seconds: number; cpu_over_gpu: number };
  audit?: { passed: boolean; checked_monthly_candidates: number; reconciled_accounts: number };
  progress?: {
    stage: string;
    variant?: string;
    completed?: number;
    total?: number;
    error?: string;
  };
  protocol?: { assumptions: string[]; finetune: { status: string } };
  data?: Record<string, unknown>;
  environment?: { gpu: string; parameters: number; precision: string; torch: string };
  rolling_selection?: {
    month: string;
    validation_max_target: string;
    winner: { score: number; config: unknown };
  }[];
};
const pct = (v: number) => (Number.isFinite(v) ? `${(v * 100).toFixed(2)}%` : '—');
const number = (v: number | null) => (v == null ? '—' : v.toFixed(4));
function Curve({ points }: { points: Point[] }) {
  const all = points.flatMap((p) => [p.nav, p.benchmark]);
  const low = Math.min(1, ...all),
    high = Math.max(1, ...all),
    span = high - low || 0.1;
  const path = (key: 'nav' | 'benchmark') =>
    points
      .map(
        (p, i) =>
          `${55 + (i / Math.max(1, points.length - 1)) * 910},${250 - ((p[key] - low) / span) * 220}`,
      )
      .join(' ');
  return (
    <>
      <Space>
        <Tag color="blue">策略净值</Tag>
        <Tag color="orange">指数基准</Tag>
      </Space>
      <svg
        viewBox="0 0 1000 290"
        role="img"
        aria-label="Kronos真实回测净值"
        style={{ width: '100%', background: '#f6f8fc', marginTop: 12 }}
      >
        {[0, 0.5, 1].map((t) => (
          <g key={t}>
            <line x1="55" x2="965" y1={250 - t * 220} y2={250 - t * 220} stroke="#ddd" />
            <text x="5" y={255 - t * 220} fontSize="13">
              {(low + t * span).toFixed(3)}
            </text>
          </g>
        ))}
        <polyline points={path('benchmark')} fill="none" stroke="#d97706" strokeWidth="2" />
        <polyline points={path('nav')} fill="none" stroke="#2563eb" strokeWidth="2" />
        <text x="55" y="280" fontSize="13">
          {points[0]?.date}
        </text>
        <text x="870" y="280" fontSize="13">
          {points[points.length - 1]?.date}
        </text>
      </svg>
    </>
  );
}
export default function KronosResults() {
  const [result, setResult] = useState<Result | null>(null),
    [error, setError] = useState(''),
    [key, setKey] = useState(''),
    [cost, setCost] = useState(0);
  useEffect(() => {
    let cancelled = false;
    async function refresh() {
      try {
        const response = await fetch('/api/v2/report-reproduction/kronos');
        if (!response.ok) throw Error(`结果读取失败（HTTP ${response.status}）`);
        const value = await response.json();
        if (!cancelled) {
          setResult(value);
          setError('');
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      }
    }
    void refresh();
    const timer = setInterval(refresh, 10000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, []);
  const variant = result?.variants.find((v) => v.id === key) ?? result?.variants[0];
  const account = variant?.accounts.find((a) => a.summary.cost_bps_each_side === cost);
  const activeProgress = result?.evaluation_progress ?? result?.progress;
  const archived = variant?.id.startsWith('legacy-') ?? false;
  const originalId = variant?.id.replace(/^legacy-/, '') ?? '';
  const selectedProtocol = archived
    ? originalId.startsWith('finetuned')
      ? result?.legacy_trained_protocol
      : result?.legacy_base_protocol
    : originalId.startsWith('finetuned')
      ? result?.trained_protocol
      : result?.protocol;
  const selectedMonthly = archived
    ? originalId.startsWith('finetuned')
      ? result?.legacy_trained_rolling_selection
      : result?.legacy_base_rolling_selection
    : originalId === 'finetuned-rolling250'
      ? result?.diagnostic_rolling250
      : originalId.startsWith('finetuned')
        ? result?.trained_rolling_selection
        : result?.rolling_selection;
  const selectedEnvironment = archived
    ? originalId.startsWith('finetuned')
      ? result?.legacy_trained_environment
      : result?.legacy_base_environment
    : originalId.startsWith('finetuned')
      ? result?.trained_environment
      : (result?.base_environment ?? result?.environment);
  return (
    <section aria-label="Kronos本地实验结果" style={{ marginTop: 24 }}>
      <Typography.Title level={4}>本地预测与回测</Typography.Title>
      {error && <Alert type="error" showIcon message={error} />}
      {!result && !error && (
        <Spin tip="读取本地实验结果">
          <div style={{ height: 80 }} />
        </Spin>
      )}
      {activeProgress && (
        <p>
          <Tag color={activeProgress.stage === 'failed' ? 'red' : 'blue'}>
            {activeProgress.stage}
          </Tag>
          {activeProgress.variant}{' '}
          {activeProgress.completed != null
            ? `累计缓存 ${activeProgress.completed} 个时点 · 当前窗口 ${activeProgress.total} 个时点`
            : ''}
          {activeProgress.error}
        </p>
      )}
      {!variant && result && <Empty description="尚无完成的本地预测，实验状态以实际进度为准" />}
      {variant && account && (
        <>
          <Alert
            type="warning"
            showIcon
            message={
              result?.full_pipeline_executed
                ? '完整微调、验证选模和滚动回测已运行；收益以本地实测为准'
                : '真实预测与指数诊断账户；正式微调与评估正在推进'
            }
            description="历史成分与复权来自大QMT本地数据，训练进度和验证损失列在下方。版本选择中明确区分微调模型与未微调对照。原始Wind数据、随机种子及部分执行细节未披露，不保证重现研报33.9%。指数不可直接交易，账户不代表可执行ETF收益。"
          />
          <KronosTraining value={result?.training} />
          {result?.parser_repair?.passed && (
            <Alert
              style={{ marginTop: 12 }}
              type="success"
              showIcon
              message="002605解析问题已修复，原始文件未被手工改写"
              description={`识别并跳过64字节特殊元数据头；${result.parser_repair.matched_quote_rows}条真实记录与大QMT对照，OHLC最大误差${result.parser_repair.ohlc_max_error}、成交量最大误差${result.parser_repair.volume_max_error_shares}股；成交额缩放精度误差最多${result.parser_repair.amount_max_error_yuan}元。`}
            />
          )}
          {result?.replication_status &&
            !result.full_pipeline_executed &&
            !result.training?.config &&
            !result.replication_status.full_pipeline_executed && (
              <Alert
                style={{ marginTop: 12 }}
                type="info"
                showIcon
                message="尚未复现研报33.9%收益与9%年化超额"
                description={
                  <>
                    {result.replication_status.reason}
                    <br />
                    {result.replication_status.comparison_caution}
                  </>
                }
              />
            )}
          {result?.trained_audit?.passed && (
            <p>
              <Tag color="green">
                {result?.revision === 'canonical-v3'
                  ? '修正实验独立核算通过'
                  : '微调结果独立核算通过'}
              </Tag>
              {result.trained_audit.checked_monthly_candidates}组月度验证分数、
              {result.trained_audit.reconciled_accounts}个成本账户已核对。
            </p>
          )}
          {result?.audit?.passed && (
            <p>
              <Tag color="green">历史对照独立核算通过</Tag>
              {result.audit.checked_monthly_candidates}组月度验证分数、
              {result.audit.reconciled_accounts}个成本账户已核对。
            </p>
          )}
          {result?.offline_inspection && (
            <p>
              <Tag color="blue">QMT离线读取已验证</Tag>最新成分池 {result.offline_inspection.total}{' '}
              只股票中，{result.offline_inspection.readable} 只日线文件可解析，
              {result.offline_inspection.has_training_and_validation}{' '}
              只在训练期和验证期分别有至少255条记录。这是旧对照实验的最新成分池检查；微调使用上方独立历史成分面板，新增数据不覆盖旧快照。
            </p>
          )}
          {result?.hardware_benchmark && (
            <p>
              历史批量硬件测试（不是修正后单日期调用的速度）：相同4个预测时点、每时点10条采样，GPU耗时{' '}
              {result.hardware_benchmark.gpu_seconds.toFixed(2)} 秒，CPU耗时{' '}
              {result.hardware_benchmark.cpu_seconds.toFixed(2)} 秒，GPU约快{' '}
              {result.hardware_benchmark.cpu_over_gpu.toFixed(1)}{' '}
              倍。计时包含预处理和传输，CPU/GPU随机流可能不同。
            </p>
          )}
          <Space wrap style={{ margin: '18px 0' }}>
            <Select
              aria-label="选择实验版本"
              value={variant.id}
              onChange={setKey}
              style={{ minWidth: 260, maxWidth: '100%' }}
              options={result?.variants.map((v) => ({ value: v.id, label: v.label }))}
            />
            <Select
              aria-label="选择交易成本"
              value={cost}
              onChange={setCost}
              options={[
                { value: 0, label: '零成本（原文未披露成本）' },
                { value: 5, label: '每边5bp成本敏感性' },
              ]}
            />
            <Button href="/api/v2/report-reproduction/kronos/export">下载真实预测与回测 ZIP</Button>
          </Space>
          <Descriptions
            bordered
            size="small"
            column={{ xs: 1, sm: 2, lg: 4 }}
            items={[
              { key: 'total', label: '区间收益', children: pct(account.summary.total_return) },
              { key: 'dd', label: '最大回撤', children: pct(account.summary.max_drawdown) },
              {
                key: 'benchmark',
                label: '指数收益',
                children: pct(account.summary.benchmark_return),
              },
              {
                key: 'excess',
                label: '区间超额（差值）',
                children: pct(account.summary.excess_return),
              },
              {
                key: 'annual-excess',
                label: '年化超额（250日收益差）',
                children: pct(
                  account.summary.annual_return -
                    ((1 + account.summary.benchmark_return) ** (250 / account.daily.length) - 1),
                ),
              },
              { key: 'count', label: '已平仓交易', children: account.summary.closed_trades },
              { key: 'exposure', label: '持仓交易日占比', children: pct(account.summary.exposure) },
              { key: 'period', label: '测试期', children: '2025-01-01 至 2025-09-30' },
              {
                key: 'open',
                label: '期末持仓',
                children: account.summary.open_position ? '仍持有，按收盘估值' : '空仓',
              },
            ]}
          />
          <Tabs
            items={[
              {
                key: 'nav',
                label: '净值与逐日账户',
                children: (
                  <>
                    <Curve points={account.daily} />
                    <Table<Point>
                      rowKey="date"
                      size="small"
                      scroll={{ x: 700 }}
                      pagination={{ pageSize: 8 }}
                      dataSource={account.daily}
                      columns={[
                        { title: '日期', dataIndex: 'date' },
                        { title: '策略净值', dataIndex: 'nav', render: number },
                        { title: '基准净值', dataIndex: 'benchmark', render: number },
                        {
                          title: '当日持仓',
                          dataIndex: 'position_held',
                          render: (v) => (v ? '持有' : '空仓'),
                        },
                        { title: '现金（初始1）', dataIndex: 'cash', render: number },
                      ]}
                    />
                  </>
                ),
              },
              {
                key: 'predictions',
                label: '真实预测',
                children: (
                  <>
                    <p>
                      第5日收盘价预测；完整1—5日 OHLCV 输出、输入截止日与随机种子见
                      ZIP。目标在测试期后的预测不计入期内预测指标。
                    </p>
                    <Table<Prediction>
                      rowKey="signal_date"
                      dataSource={variant.predictions}
                      size="small"
                      scroll={{ x: 700 }}
                      pagination={{ pageSize: 10 }}
                      columns={[
                        { title: '输入截至', dataIndex: 'signal_date' },
                        { title: '目标交易日', dataIndex: 'target_date' },
                        {
                          title: '实际生成时间（UTC）',
                          dataIndex: 'generated_at',
                          render: (v: string | undefined) =>
                            v?.slice(0, 19).replace('T', ' ') ?? '旧记录未逐行保存',
                        },
                        { title: '预测收盘', dataIndex: 'predicted_close', render: number },
                        { title: '实际收盘', dataIndex: 'actual_close', render: number },
                        {
                          title: '预测涨幅',
                          render: (_, p) => pct(p.predicted_close / p.anchor_close - 1),
                        },
                      ]}
                    />
                    <Table<Metric>
                      rowKey="horizon"
                      size="small"
                      pagination={false}
                      scroll={{ x: 780 }}
                      dataSource={variant.metrics}
                      columns={[
                        { title: '预测交易日', dataIndex: 'horizon' },
                        { title: '样本数', dataIndex: 'observations' },
                        { title: '价格Spearman', dataIndex: 'price_spearman', render: number },
                        { title: '价格MAE', dataIndex: 'price_mae', render: number },
                        { title: '收益Spearman', dataIndex: 'return_spearman', render: number },
                        { title: '方向准确率', dataIndex: 'direction_accuracy', render: pct },
                      ]}
                    />
                  </>
                ),
              },
              {
                key: 'trades',
                label: '成交与持仓',
                children: (
                  <>
                    <p>
                      次日开盘买入，第5个持仓交易日收盘退出；持仓期间忽略新信号。退出时点为原文未明确部分的复现假设。
                    </p>
                    <Table
                      rowKey={(_, i) => String(i)}
                      size="small"
                      dataSource={account.trades}
                      pagination={{ pageSize: 10 }}
                      scroll={{ x: 850 }}
                      columns={[
                        { title: '信号日', dataIndex: 'signal_date' },
                        { title: '开仓日', dataIndex: 'entry_date' },
                        { title: '平仓日', dataIndex: 'exit_date' },
                        { title: '买入价', dataIndex: 'entry_price', render: number },
                        { title: '卖出价', dataIndex: 'exit_price', render: number },
                        { title: '持有交易日', dataIndex: 'holding_sessions' },
                        { title: '净收益率', dataIndex: 'net_return', render: pct },
                      ]}
                    />
                  </>
                ),
              },
              {
                key: 'audit',
                label: '口径与运行证据',
                children: (
                  <>
                    <Descriptions
                      column={1}
                      size="small"
                      bordered
                      items={[
                        { key: 'gpu', label: '设备', children: result?.environment?.gpu },
                        {
                          key: 'model',
                          label: '模型参数量',
                          children: result?.environment?.parameters?.toLocaleString(),
                        },
                        {
                          key: 'precision',
                          label: '精度',
                          children: result?.environment?.precision,
                        },
                        { key: 'torch', label: 'PyTorch', children: result?.environment?.torch },
                      ]}
                    />
                    <details>
                      <summary>当前版本模型与推理身份</summary>
                      <pre style={{ whiteSpace: 'pre-wrap' }}>
                        {JSON.stringify(selectedEnvironment, null, 2)}
                      </pre>
                    </details>
                    <ul>
                      {selectedProtocol?.assumptions.map((s) => (
                        <li key={s}>{s}</li>
                      ))}
                    </ul>
                    <details>
                      <summary>数据身份与哈希</summary>
                      <pre style={{ whiteSpace: 'pre-wrap' }}>
                        {JSON.stringify(result?.data, null, 2)}
                      </pre>
                    </details>
                    <details>
                      <summary>每月参数选择与标签成熟截止</summary>
                      <pre style={{ whiteSpace: 'pre-wrap' }}>
                        {JSON.stringify(selectedMonthly, null, 2)}
                      </pre>
                    </details>
                  </>
                ),
              },
            ]}
          />
        </>
      )}
    </section>
  );
}
