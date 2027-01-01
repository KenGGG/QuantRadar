import { useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Empty,
  Form,
  InputNumber,
  Select,
  Space,
  Table,
  Tabs,
  Tag,
} from 'antd';
import type { ReactNode } from 'react';
import {
  bookInputs,
  chartPoints,
  equalAllocations,
  type AllocationInput,
  type BookFrequency,
} from './ValidationBookLogic';
import './ValidationBook.css';

type RunChoice = {
  id: string;
  name: string;
  revision: number;
  start: string | null;
  end: string | null;
};
type Catalog = {
  runs: RunChoice[];
  fixed_etf: {
    available: boolean;
    reason?: string;
    choices: { id: string; name: string; revision: string; rule: string }[];
  };
};
type Evidence = {
  kind: 'run' | 'fixed_etf';
  run_id?: string;
  revision_id?: string;
  artifacts: { name: string; sha256: string; bytes?: number }[];
  positions_note: string;
  standalone_initial_cash?: number;
  reference_fees?: number;
  reference_fill_counts?: { filled: number; partial: number; rejected: number };
  snapshot?: { label: string; hash: string; warnings: string[] };
  rule?: { revision: string; rule: string };
};
type Source = {
  id: string;
  name: string;
  start: string;
  end: string;
  observations: number;
  common_position_observations: number;
  evidence: Evidence;
};
type BookDay = {
  date: string;
  equity: number;
  total_return: number;
  interval_return: number;
  drawdown: number;
  reserve_cash: number;
  reserve_weight: number;
  total_cash: number | null;
  sleeves: {
    value: number;
    actual_weight: number;
    before_weight: number;
    internal_cash_weight: number | null;
  }[];
};
type Transfer = {
  date: string;
  phase: 'initial' | 'rebalance';
  turnover: number;
  turnover_fraction: number;
  fee: number;
  transfers: number[];
};
type BookResult = {
  version: number;
  request: ReturnType<typeof bookInputs>;
  methods: Record<string, string>;
  alignment: {
    start: string;
    end: string;
    observations: number;
    overlap_start: string;
    overlap_end: string;
    excluded_dates: string[];
    excluded_by_source: Record<string, number>;
  };
  sources: Source[];
  days: BookDay[];
  trades: Transfer[];
  summary: {
    total_return: number;
    final_equity: number;
    max_drawdown: number;
    peak: string;
    trough: string;
    fees: number;
    turnover: number;
    return_contributions: number[];
    drawdown_contributions: number[];
    fee_return_contribution: number;
    fee_drawdown_contribution: number;
  };
  correlation: { intervals: number; matrix: (number | null)[][] };
  holdings_overlap: {
    left: string;
    right: string;
    observations: number;
    mean_weight: number | null;
    latest: { weight: number; symbols: string[] } | null;
  }[];
};

const frequencies: { value: BookFrequency; label: string }[] = [
  { value: 'none', label: '仅初始分配' },
  { value: 'daily', label: '每个共同观测日' },
  { value: 'weekly', label: '每周首个共同观测日' },
  { value: 'monthly', label: '每月首个共同观测日' },
];
const yuan = new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' });
const percentage = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 2 });
const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 4 });
const pct = (value: number | null) => (value === null ? '不可用' : percentage.format(value || 0));
const money = (value: number | null) => (value === null ? '不可用' : yuan.format(value || 0));
const label = (source: Source) =>
  source.evidence.kind === 'run' ? `${source.name} · ${source.id.slice(0, 8)}` : source.name;

async function request<T>(path: string, signal: AbortSignal, body?: unknown): Promise<T> {
  const response = await fetch('/api/v2/validation/book' + path, {
    method: body ? 'POST' : 'GET',
    signal,
    credentials: 'same-origin',
    cache: 'no-store',
    headers: body ? { 'Content-Type': 'application/json' } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const json = await response.json().catch(() => null);
  if (!response.ok || json === null) {
    throw Error(
      typeof json?.detail === 'string' ? json.detail : `组合研究请求失败（${response.status}）。`,
    );
  }
  return json as T;
}

function download(filename: string, content: unknown) {
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(content, null, 2)], { type: 'application/json' }),
  );
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function Metric({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="validation-book-metric">
      <dt>{title}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function Curve({
  title,
  days,
  field,
}: {
  title: string;
  days: BookDay[];
  field: 'total_return' | 'drawdown';
}) {
  const series = days.map((day) => ({
    date: day.date,
    value: day[field] * (field === 'drawdown' ? -1 : 1),
  }));
  const { high, low, zero, points } = chartPoints(series);
  return (
    <figure className="validation-book-curve">
      <figcaption>{title}</figcaption>
      <div className="validation-book-chart-body">
        <div className="validation-book-scale" aria-hidden="true">
          <span>{pct(high)}</span>
          <span>{pct(low)}</span>
        </div>
        <svg
          viewBox="0 0 400 120"
          preserveAspectRatio="none"
          role="img"
          aria-label={`${title}，最高 ${pct(high)}，最低 ${pct(low)}，期末 ${pct(series[series.length - 1].value)}`}
        >
          <line x1="2" y1={zero} x2="398" y2={zero} stroke="currentColor" opacity="0.3" />
          <polyline
            points={points}
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            vectorEffect="non-scaling-stroke"
          />
        </svg>
      </div>
      <div className="validation-book-axis">
        <span>{days[0].date}</span>
        <span>{days[days.length - 1].date}</span>
      </div>
    </figure>
  );
}

function History({ result }: { result: BookResult }) {
  const [selected, setSelected] = useState(result.alignment.end);
  const day =
    result.days.find((row) => row.date === selected) ?? result.days[result.days.length - 1];
  const rows = result.sources.map((source, i) => ({
    key: source.id,
    name: label(source),
    target: result.request.allocations[i].weight,
    before: day.sleeves[i].before_weight,
    actual: day.sleeves[i].actual_weight,
    value: day.sleeves[i].value,
    inside: day.sleeves[i].internal_cash_weight,
  }));
  return (
    <Space direction="vertical" size="middle" className="validation-book-wide">
      <div className="validation-book-inline">
        <label htmlFor="validation-book-day">观测日</label>
        <Select
          id="validation-book-day"
          value={day.date}
          onChange={setSelected}
          showSearch
          options={result.days.map((o) => ({ value: o.date, label: o.date })).reverse()}
        />
      </div>
      <dl className="validation-book-metrics">
        <Metric title="调资后权益">{money(day.equity)}</Metric>
        <Metric title="组合留存现金">
          {money(day.reserve_cash)}（{pct(day.reserve_weight)}）
        </Metric>
        <Metric title="现金合计（含策略内）">{money(day.total_cash)}</Metric>
        <Metric title="本观测区间净收益">{pct(day.interval_return)}</Metric>
      </dl>
      <Table
        size="small"
        rowKey="key"
        dataSource={rows}
        pagination={false}
        scroll={{ x: 730 }}
        columns={[
          { title: '来源', dataIndex: 'name' },
          { title: '目标权重', dataIndex: 'target', render: pct },
          { title: '调资前权重', dataIndex: 'before', render: pct },
          { title: '调资后实际权重', dataIndex: 'actual', render: pct },
          { title: '分配权益', dataIndex: 'value', render: money },
          { title: '策略内现金占其权益', dataIndex: 'inside', render: pct },
        ]}
      />
    </Space>
  );
}

function Attribution({ result }: { result: BookResult }) {
  const { summary, sources } = result;
  const rows = sources
    .map((source, index) => ({
      key: source.id,
      name: label(source),
      gain: summary.return_contributions[index],
      loss: summary.drawdown_contributions[index],
    }))
    .concat([
      {
        key: 'fees',
        name: '组合调资费',
        gain: summary.fee_return_contribution,
        loss: summary.fee_drawdown_contribution,
      },
      { key: 'total', name: '组合合计', gain: summary.total_return, loss: summary.max_drawdown },
    ]);
  return (
    <Space direction="vertical" className="validation-book-wide">
      <div>{`最大回撤区间 ${summary.peak} 至 ${summary.trough}。回撤贡献正值为亏损，负值为抵消。`}</div>
      <Table
        size="small"
        rowKey="key"
        dataSource={rows}
        pagination={false}
        scroll={{ x: 480 }}
        columns={[
          { title: '来源', dataIndex: 'name' },
          { title: '累计收益贡献', dataIndex: 'gain', render: pct },
          { title: '最大回撤贡献', dataIndex: 'loss', render: pct },
        ]}
      />
    </Space>
  );
}

function Transfers({ result }: { result: BookResult }) {
  return (
    <Table<Transfer>
      size="small"
      rowKey="date"
      dataSource={[...result.trades].reverse()}
      pagination={{ pageSize: 12, showSizeChanger: false }}
      scroll={{ x: 560 }}
      expandable={{
        expandedRowRender: (row) => (
          <ul className="validation-book-transfers">
            {result.sources.map((source, index) => {
              const amount = row.transfers[index];
              const transfer =
                amount === 0
                  ? '无划拨'
                  : `${amount > 0 ? '划入' : '划出'} ${money(Math.abs(amount))}`;
              return (
                <li key={source.id}>
                  {label(source)} · {transfer}
                </li>
              );
            })}
          </ul>
        ),
      }}
      columns={[
        { title: '日期', dataIndex: 'date' },
        {
          title: '阶段',
          dataIndex: 'phase',
          render: (phase) => (phase === 'initial' ? '初始划拨' : '再平衡'),
        },
        { title: '一程调资额', dataIndex: 'turnover', render: money },
        { title: '占调资前权益', dataIndex: 'turnover_fraction', render: pct },
        { title: '组合费用', dataIndex: 'fee', render: money },
      ]}
    />
  );
}

function Risk({ result }: { result: BookResult }) {
  const names = new Map(result.sources.map((source) => [source.id, label(source)]));
  return (
    <Space direction="vertical" size="middle" className="validation-book-wide">
      <div>{`Pearson 收益相关性 · ${result.correlation.intervals} 个相同观测区间`}</div>
      <Table
        size="small"
        rowKey="id"
        dataSource={result.sources.map((source, i) => ({
          id: source.id,
          name: label(source),
          correlations: result.correlation.matrix[i],
        }))}
        pagination={false}
        scroll={{ x: 135 * (result.sources.length + 1) }}
        columns={[
          { title: '来源', dataIndex: 'name', width: 160 },
          ...result.sources.map((source, i) => ({
            title: label(source),
            key: source.id,
            render: (_: unknown, row: { correlations: (number | null)[] }) =>
              row.correlations[i] === null ? '不可用' : number.format(row.correlations[i]!),
          })),
        ]}
      />
      <div>持仓重叠 · 以已核对的实际持仓市值计算</div>
      {result.holdings_overlap.every((pair) => !pair.observations) && (
        <Alert
          type="info"
          showIcon
          message="持仓重叠不可用"
          description="所选来源之间没有可同时核对的持仓日。"
        />
      )}
      <Table
        size="small"
        rowKey={(row) => `${row.left}/${row.right}`}
        dataSource={result.holdings_overlap}
        pagination={{ pageSize: 10, showSizeChanger: false }}
        scroll={{ x: 730 }}
        columns={[
          {
            title: '策略对',
            render: (_, row) => `${names.get(row.left)} / ${names.get(row.right)}`,
          },
          { title: '可核对日数', dataIndex: 'observations' },
          { title: '平均重叠', dataIndex: 'mean_weight', render: pct },
          { title: '期末重叠', render: (_, row) => pct(row.latest?.weight ?? null) },
          {
            title: '期末共同证券',
            render: (_, row) => (row.latest ? row.latest.symbols.join('、') || '无' : '不可用'),
          },
        ]}
      />
    </Space>
  );
}

function BookEvidence({ result }: { result: BookResult }) {
  const fixedSnapshot = result.sources.find((source) => source.evidence.snapshot)?.evidence
    .snapshot;
  return (
    <div className="validation-book-evidence">
      <ul>
        {Object.values(result.methods).map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
      <p>{`原始共同覆盖区间 ${result.alignment.overlap_start} 至 ${result.alignment.overlap_end}。区间内有 ${result.alignment.excluded_dates.length} 个至少缺少一个来源净值的日期。`}</p>
      {result.alignment.excluded_dates.length > 0 && (
        <details>
          <summary>查看缺少来源净值的日期</summary>
          <p>{result.alignment.excluded_dates.join('、')}</p>
        </details>
      )}
      {fixedSnapshot && (
        <details>
          <summary>{fixedSnapshot.label}</summary>
          <p>
            快照 SHA-256 · <code>{fixedSnapshot.hash}</code>
          </p>
          <ul>
            {fixedSnapshot.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </details>
      )}
      {result.sources.map((source) => {
        const evidence = source.evidence;
        return (
          <details key={source.id}>
            <summary>{label(source)}</summary>
            <p>{`${source.start} 至 ${source.end} · ${source.observations} 个净值观测 · ${source.common_position_observations} 个共同日期通过持仓核对`}</p>
            <p>{`原始共同覆盖区间内，本来源少了 ${result.alignment.excluded_by_source[source.id]} 个其他来源可见的净值日。`}</p>
            {evidence.kind === 'run' && (
              <p>
                回测 {evidence.run_id} · 版本 {evidence.revision_id}
              </p>
            )}
            {evidence.rule && (
              <p>
                {evidence.rule.revision} · {evidence.rule.rule}
              </p>
            )}
            {evidence.reference_fill_counts && (
              <p>{`独立参考本金 ${money(evidence.standalone_initial_cash ?? null)} · 独立费用 ${money(evidence.reference_fees ?? null)} · 完全成交 ${evidence.reference_fill_counts.filled} 笔 · 部分成交 ${evidence.reference_fill_counts.partial} 笔 · 拒绝 ${evidence.reference_fill_counts.rejected} 笔`}</p>
            )}
            <p>{evidence.positions_note}</p>
            <ul>
              {evidence.artifacts.map((artifact) => (
                <li key={artifact.name}>
                  <strong>{artifact.name}</strong> · <code>{artifact.sha256}</code>
                </li>
              ))}
            </ul>
          </details>
        );
      })}
    </div>
  );
}

function Results({ result }: { result: BookResult }) {
  const { days, summary, alignment, request: inputs } = result;
  const evidence = {
    version: result.version,
    request: inputs,
    alignment,
    sources: result.sources,
    methods: result.methods,
  };
  return (
    <Card title="组合结果" className="validation-book-card">
      <div className="validation-book-inline">
        <span>{`${alignment.start} 至 ${alignment.end} · ${alignment.observations} 个共同观测日`}</span>
        <Button onClick={() => download('组合研究结果.json', result)}>下载结果 JSON</Button>
        <Button onClick={() => download('组合研究证据.json', evidence)}>下载证据 JSON</Button>
      </div>
      <p className="validation-book-muted">{`初始资金 ${money(inputs.initial_cash)} · ${frequencies.find(({ value }) => value === inputs.frequency)?.label} · 调资费率 ${number.format(inputs.transfer_fee_bps)} 基点`}</p>
      {alignment.excluded_dates.length > 0 && (
        <Alert
          type="info"
          showIcon
          message={`区间内有 ${alignment.excluded_dates.length} 个日期缺少共同净值。跨缺口按区间收益估值。`}
        />
      )}
      <dl className="validation-book-metrics">
        <Metric title="累计收益">{pct(summary.total_return)}</Metric>
        <Metric title="最大回撤">{pct(summary.max_drawdown)}</Metric>
        <Metric title="期末权益">{money(summary.final_equity)}</Metric>
        <Metric title="累计调资额">{money(summary.turnover)}</Metric>
        <Metric title="累计调资费">{money(summary.fees)}</Metric>
      </dl>
      <div className="validation-book-charts">
        <Curve title="组合累计收益" days={days} field="total_return" />
        <Curve title="组合回撤" days={days} field="drawdown" />
      </div>
      <Tabs
        items={[
          { key: 'allocation', label: '权重与现金', children: <History result={result} /> },
          { key: 'trades', label: '调资明细', children: <Transfers result={result} /> },
          {
            key: 'attribution',
            label: '收益与回撤贡献',
            children: <Attribution result={result} />,
          },
          { key: 'risk', label: '相关性与持仓重叠', children: <Risk result={result} /> },
          { key: 'evidence', label: '证据与口径', children: <BookEvidence result={result} /> },
        ]}
      />
    </Card>
  );
}

export default function ValidationBook() {
  const [catalog, setCatalog] = useState<Catalog>();
  const [catalogError, setCatalogError] = useState('');
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [reload, setReload] = useState(0);
  const [allocations, setAllocations] = useState<AllocationInput[]>([]);
  const [initialCash, setCash] = useState<number | null>(100_000);
  const [frequency, setFrequency] = useState<BookFrequency>('monthly');
  const [fee, setFee] = useState<number | null>(0);
  const [result, setResult] = useState<BookResult>();
  const [resultVersion, setResultVersion] = useState(0);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const pending = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setCatalogLoading(true);
    setCatalogError('');
    void request<Catalog>('/sources', controller.signal)
      .then(setCatalog)
      .catch((e: Error) => {
        if (!controller.signal.aborted) setCatalogError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setCatalogLoading(false);
      });
    return () => controller.abort();
  }, [reload]);
  useEffect(() => () => pending.current?.abort(), []);

  const runChoices =
    catalog?.runs.map((run) => ({
      value: run.id,
      label: `${run.name} · v${run.revision} · ${run.start ?? '?'} 至 ${run.end ?? '?'} · ${run.id}`,
    })) ?? [];
  const builtinChoices = catalog?.fixed_etf.available
    ? catalog.fixed_etf.choices.map((entry) => ({
        value: entry.id,
        label: `${entry.name} · ${entry.revision}`,
      }))
    : [];
  const names = new Map([
    ...(catalog?.runs.map((run) => [run.id, `${run.name} · ${run.id.slice(0, 8)}`] as const) ?? []),
    ...(catalog?.fixed_etf.choices.map((entry) => [entry.id, entry.name] as const) ?? []),
  ]);
  const selected = allocations.map((item) => item.id);
  const total = allocations.reduce((sum, item) => sum + (item.percent ?? 0), 0);

  async function run() {
    if (pending.current) return;
    const controller = new AbortController();
    setError('');
    try {
      const body = bookInputs(allocations, initialCash, frequency, fee);
      pending.current = controller;
      setRunning(true);
      setResult(undefined);
      const response = await request<BookResult>('', controller.signal, body);
      if (!controller.signal.aborted) {
        setResult(response);
        setResultVersion((previous) => previous + 1);
      }
    } catch (failure) {
      if (!controller.signal.aborted) setError((failure as Error).message);
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setRunning(false);
    }
  }

  return (
    <section className="validation-book" aria-label="多策略组合研究">
      <Card title="多策略组合研究" className="validation-book-card">
        <Alert type="info" showIcon message="按独立策略净值分配资金，无法抵消单证券委托。" />
        {catalogError && <Alert type="error" showIcon message={catalogError} />}
        {catalog && !catalog.fixed_etf.available && (
          <Alert
            type="warning"
            showIcon
            message="固定 ETF 样本不可用"
            description={catalog.fixed_etf.reason}
          />
        )}
        {catalog && !runChoices.length && builtinChoices.length > 0 && (
          <p className="validation-book-muted">暂无已登记的成功回测，可使用固定三 ETF 冻结样本。</p>
        )}
        <Form layout="vertical" onFinish={run} disabled={running}>
          <div className="validation-book-inline">
            {builtinChoices.length > 0 && (
              <Button
                onClick={() =>
                  setAllocations(equalAllocations(builtinChoices.map((entry) => entry.value)))
                }
              >
                选用固定三 ETF
              </Button>
            )}
            <Button loading={catalogLoading} onClick={() => setReload((value) => value + 1)}>
              刷新来源列表
            </Button>
          </div>
          <Form.Item label="回测或固定策略" htmlFor="validation-book-sources">
            <Select
              id="validation-book-sources"
              mode="multiple"
              maxCount={12}
              optionFilterProp="label"
              value={selected}
              maxTagCount="responsive"
              loading={catalogLoading}
              placeholder="选择 2 至 12 个来源或搜索回测 ID"
              notFoundContent="没有可选来源"
              options={[
                { label: '成功回测（计算时校验日账）', options: runChoices },
                { label: '固定三 ETF 样本独立模拟', options: builtinChoices },
              ]}
              onChange={(ids: string[]) => {
                const defaults = equalAllocations(ids);
                setAllocations(
                  ids.map(
                    (id, index) =>
                      allocations.find((entry) => entry.id === id) ??
                      (allocations.length === 0 ? defaults[index] : { id, percent: null }),
                  ),
                );
              }}
            />
          </Form.Item>
          {allocations.length > 0 && (
            <>
              <div className="validation-book-inline">
                <Button onClick={() => setAllocations(equalAllocations(selected))}>平均分配</Button>
                <Tag
                  color={total > 100 + 1e-12 ? 'error' : 'default'}
                >{`已分配 ${number.format(total)}% · 组合留存 ${number.format(Math.max(0, 100 - total))}%`}</Tag>
              </div>
              <div className="validation-book-fields">
                {allocations.map((item, index) => (
                  <Form.Item
                    key={item.id}
                    label={`${names.get(item.id) ?? item.id} 权重（%）`}
                    htmlFor={`validation-book-weight-${index}`}
                  >
                    <InputNumber
                      id={`validation-book-weight-${index}`}
                      value={item.percent}
                      min={0}
                      max={100}
                      step={1}
                      onChange={(percent) =>
                        setAllocations((previous) =>
                          previous.map((row) => (row.id === item.id ? { ...row, percent } : row)),
                        )
                      }
                    />
                  </Form.Item>
                ))}
              </div>
            </>
          )}
          <div className="validation-book-fields">
            <Form.Item label="初始资金（元）" htmlFor="validation-book-cash">
              <InputNumber
                id="validation-book-cash"
                value={initialCash}
                min={0}
                step={1000}
                onChange={setCash}
              />
            </Form.Item>
            <Form.Item label="再平衡频率" htmlFor="validation-book-frequency">
              <Select
                id="validation-book-frequency"
                value={frequency}
                options={frequencies}
                onChange={setFrequency}
              />
            </Form.Item>
            <Form.Item
              label="组合调资费率（基点）"
              htmlFor="validation-book-fee"
              extra="1 基点等于 0.01%，首次划拨也计费。"
            >
              <InputNumber
                id="validation-book-fee"
                min={0}
                value={fee}
                step={1}
                onChange={setFee}
              />
            </Form.Item>
          </div>
          <Button
            type="primary"
            htmlType="submit"
            loading={running}
            disabled={allocations.length < 2}
          >
            计算组合
          </Button>
        </Form>
      </Card>
      {error && <Alert type="error" showIcon message="无法计算组合" description={error} />}
      {result ? (
        <Results key={resultVersion} result={result} />
      ) : (
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={running ? '正在核对输入并计算组合…' : '计算完成后可查看组合结果和证据。'}
        />
      )}
    </section>
  );
}
