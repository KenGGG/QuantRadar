import { useEffect, useMemo, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Empty,
  Input,
  Select,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import './hmm.css';
import HmmDiagnostics, { type Diagnostic } from './HmmDiagnostics';
type Metrics = Record<string, number | string | null>;
type Account = {
  id: string;
  label: string;
  market: string;
  kind: string;
  mode?: string;
  metrics: Metrics;
  future_information: boolean;
  arithmetic_audited: boolean;
};
type BenchmarkGrid = {
  local_value: number;
  difference_display_units: number;
  matches_display: boolean;
  start: string;
  end: string;
  periods: number;
  source: string;
};
type PaperConvention = { local_value: number; within_provisional_half_point: boolean };
type StableLabel = { local_value: number | null; diagnostic_local_value?: number; status: string };
type Comparison = {
  id: string;
  table: string;
  row: string;
  metric: string;
  pdf_page: number;
  displayed_value: number;
  local_value: number | null;
  diagnostic_local_value?: number;
  diagnostic_total_cap_value?: number;
  difference?: number;
  difference_display_units?: number;
  diagnostic_difference?: number;
  within_provisional_percentage_tolerance?: boolean | null;
  status: string;
  reason?: string;
  uses_future_state_set: boolean;
  benchmark_grid?: BenchmarkGrid;
  stable_label?: StableLabel;
  paper_convention_diagnostic?: PaperConvention;
};
type Screen = {
  feature: string;
  valid_scores: number;
  score: number | null;
  available_case_score_diagnostic: number | null;
  selected: boolean;
  failure_reason: string;
};
type View = {
  notes: string[];
  counts: Record<string, number>;
  comparisons: Comparison[];
  accounts: Account[];
  diagnostic: Diagnostic;
  feature_screen: Screen[];
  pool_comparison: {
    row: string;
    local_initial_pool: number[];
    local_terminal_pool: number[];
    future_information: boolean;
  }[];
};
type Curve = { id: string; points: { date: string; nav: number }[]; files: Record<string, string> };
const number = (v: unknown) =>
  typeof v === 'number' ? v.toLocaleString('zh-CN', { maximumFractionDigits: 4 }) : '—';
const status: Record<string, string> = {
  different: '数值不同',
  matched_display_precision: '显示容差内',
  unavailable: '未定义／缺结果',
  diagnostic_not_comparable: '缺口诊断 · 不直接比较',
};
const colors = ['#176c84', '#c77728', '#7955aa'];

function Chart({ curves, accounts }: { curves: Curve[]; accounts: Account[] }) {
  const [log, setLog] = useState(false),
    [hover, setHover] = useState<number | null>(null);
  const points = curves.flatMap((c) => c.points);
  if (!points.length) return <Empty description="选择账户查看完整净值曲线" />;
  const first = Math.min(...points.map((p) => Date.parse(p.date))),
    last = Math.max(...points.map((p) => Date.parse(p.date)));
  const val = (n: number) => (log ? Math.log(n) : n);
  const all = points.map((p) => val(p.nav));
  const lo = Math.min(val(1), ...all);
  let hi = Math.max(val(1), ...all);
  if (hi === lo) hi = lo + 1;
  const x = (d: string) => 60 + ((Date.parse(d) - first) / (last - first || 1)) * 810,
    y = (n: number) => 270 - ((val(n) - lo) / (hi - lo)) * 230;
  const selected =
    hover == null
      ? []
      : curves.map((c) => ({
          curve: c,
          point: c.points.reduce((a, b) =>
            Math.abs(Date.parse(a.date) - hover) < Math.abs(Date.parse(b.date) - hover) ? a : b,
          ),
        }));
  return (
    <div className="hmm-chart">
      <Space wrap>
        <Typography.Title level={5}>累计净值 · 初始资金归一为1</Typography.Title>
        <Checkbox checked={log} onChange={(e) => setLog(e.target.checked)}>
          对数刻度
        </Checkbox>
      </Space>
      <svg
        viewBox="0 0 920 320"
        role="img"
        aria-label="所选HMM账户完整日期净值对照"
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          setHover(
            first +
              Math.max(0, Math.min(1, (((e.clientX - r.left) / r.width) * 920 - 60) / 810)) *
                (last - first),
          );
        }}
      >
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <g key={f}>
            <line x1="60" x2="870" y1={270 - f * 230} y2={270 - f * 230} stroke="#dce5e9" />
            <text x="52" y={275 - f * 230} textAnchor="end" fontSize="11" fill="#63727d">
              {(log ? Math.exp(lo + f * (hi - lo)) : lo + f * (hi - lo)).toFixed(1)}
            </text>
          </g>
        ))}
        {curves.map((c, i) => (
          <path
            key={c.id}
            d={c.points
              .map((p, j) => `${j ? 'L' : 'M'}${x(p.date).toFixed(2)},${y(p.nav).toFixed(2)}`)
              .join(' ')}
            fill="none"
            stroke={colors[i]}
            strokeWidth="2"
          />
        ))}
        <text x="60" y="300" fontSize="12">
          {new Date(first).toISOString().slice(0, 10)}
        </text>
        <text x="870" y="300" textAnchor="end" fontSize="12">
          {new Date(last).toISOString().slice(0, 10)}
        </text>
        {selected.map(({ curve, point }, i) => (
          <circle key={curve.id} cx={x(point.date)} cy={y(point.nav)} r="4" fill={colors[i]} />
        ))}
      </svg>
      <div aria-live="polite">
        {curves.map((c, i) => {
          const a = accounts.find((a) => a.id === c.id),
            p = selected[i]?.point;
          return (
            <p key={c.id} style={{ color: colors[i] }}>
              <strong>{a?.label ?? c.id}</strong>
              {a?.future_information && <Tag color="red">未来信息诊断</Tag>} · {p ? p.date : '期末'}
              净值 {number(p?.nav ?? c.points[c.points.length - 1]?.nav)}{' '}
              <a href={c.files.daily}>每日账本CSV</a> · <a href={c.files.trades}>成交CSV</a>
            </p>
          );
        })}
      </div>
    </div>
  );
}

export default function HmmPaperResults({ paper }: { paper: number }) {
  const [view, setView] = useState<View | null>(null),
    [error, setError] = useState(''),
    [selected, setSelected] = useState<string[]>(
      paper === 1
        ? ['long_short', 'buffered_index_hedge']
        : ['CSI300-published_six-9-dynamic', 'CSI300-published_six-9-static'],
    ),
    [curves, setCurves] = useState<Curve[]>([]),
    [loading, setLoading] = useState(false);
  const [market, setMarket] = useState('all'),
    [kind, setKind] = useState('all'),
    [query, setQuery] = useState(''),
    [hideFuture, setHideFuture] = useState(true),
    [table, setTable] = useState('all'),
    [comparisonFilter, setComparisonFilter] = useState('all');
  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        const r = await fetch(`/api/v2/hmm-papers/${paper}`);
        if (!r.ok) throw Error(`研究结果读取失败 HTTP ${r.status}`);
        const v = await r.json();
        if (!cancelled) {
          setView(v);
          setError('');
        }
      } catch (e) {
        if (!cancelled) setError(String(e));
      }
    }
    void load();
    const timer = setInterval(load, 15000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [paper]);
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    Promise.all(
      selected.map(async (id) => {
        const r = await fetch(`/api/v2/hmm-papers/${paper}/accounts/${encodeURIComponent(id)}`, {
          signal: controller.signal,
        });
        if (!r.ok) throw Error(`账户读取失败 HTTP ${r.status}`);
        return r.json() as Promise<Curve>;
      }),
    )
      .then(setCurves)
      .catch((e) => {
        if (!controller.signal.aborted) setError(String(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [paper, selected]);
  const visible = useMemo(
    () =>
      view?.accounts.filter(
        (a) =>
          (market === 'all' || a.market === market) &&
          (kind === 'all' || a.kind === kind) &&
          (!hideFuture || !a.future_information) &&
          `${a.label} ${a.id}`.toLowerCase().includes(query.toLowerCase()),
      ) ?? [],
    [view, market, kind, hideFuture, query],
  );
  if (!view) return error ? <Alert type="error" message={error} /> : <Spin />;
  const comparisons = view.comparisons.filter(
    (r) =>
      (table === 'all' || r.table === table) &&
      (comparisonFilter === 'all' || r.status === comparisonFilter),
  );
  return (
    <div className="hmm-results">
      {error && <Alert type="error" message={error} />}
      <Alert
        type="warning"
        showIcon
        message="严格数值复现未通过"
        description={
          <ul>
            {view.notes.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        }
      />
      <Tabs
        defaultActiveKey="accounts"
        items={[
          {
            key: 'diagnostics',
            label: paper === 1 ? '因子与十档诊断' : '状态识别与动态池',
            children: <HmmDiagnostics data={view.diagnostic} />,
          },
          {
            key: 'accounts',
            label: `账户与曲线（${view.accounts.length}）`,
            children: (
              <>
                <Space wrap className="hmm-filters">
                  <Select
                    aria-label="选择市场"
                    value={market}
                    onChange={setMarket}
                    options={['all', ...new Set(view.accounts.map((a) => a.market))].map((v) => ({
                      value: v,
                      label: v === 'all' ? '全部市场' : v,
                    }))}
                  />
                  <Select
                    aria-label="选择账户类型"
                    value={kind}
                    onChange={setKind}
                    options={['all', ...new Set(view.accounts.map((a) => a.kind))].map((v) => ({
                      value: v,
                      label: v === 'all' ? '全部账户类型' : v,
                    }))}
                  />
                  <Checkbox checked={hideFuture} onChange={(e) => setHideFuture(e.target.checked)}>
                    候选列表隐藏未来信息诊断
                  </Checkbox>
                  <Input.Search
                    aria-label="搜索HMM账户"
                    placeholder="搜索特征、状态数或账户"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                  />
                </Space>
                <Select
                  className="hmm-account-select"
                  aria-label="选择净值对照账户"
                  mode="multiple"
                  maxCount={3}
                  showSearch
                  optionFilterProp="label"
                  value={selected}
                  onChange={setSelected}
                  options={visible.map((a) => ({
                    value: a.id,
                    label: a.label + (a.future_information ? ' · 未来信息诊断' : ''),
                  }))}
                  placeholder="最多选择三个账户对照"
                />
                <Spin spinning={loading}>
                  <Chart curves={curves} accounts={view.accounts} />
                </Spin>
                <Table<Account>
                  rowKey="id"
                  size="small"
                  dataSource={visible}
                  scroll={{ x: 1000 }}
                  pagination={{ pageSize: 10, showSizeChanger: true }}
                  columns={[
                    {
                      title: '账户',
                      dataIndex: 'label',
                      width: 400,
                      render: (v: string, a) => (
                        <>
                          <Button type="link" onClick={() => setSelected([a.id])}>
                            {v}
                          </Button>
                          {a.future_information && <Tag color="red">未来信息</Tag>}
                          <div>
                            {a.kind} · {a.market} ·{' '}
                            {a.arithmetic_audited ? '本地核算通过' : '尚未通过核算'}
                          </div>
                        </>
                      ),
                    },
                    { title: '累计收益%', render: (_, a) => number(a.metrics.return_pct) },
                    { title: '年化收益%', render: (_, a) => number(a.metrics.annual_pct) },
                    {
                      title: '最大回撤%',
                      render: (_, a) =>
                        number(
                          typeof a.metrics.drawdown_pct === 'number'
                            ? Math.abs(a.metrics.drawdown_pct)
                            : null,
                        ),
                    },
                    {
                      title: '费用（元）',
                      render: (_, a) => number(a.metrics.cost_cny ?? a.metrics.fees_cny),
                    },
                    {
                      title: '年化与份额口径',
                      render: (_, a) =>
                        paper === 1
                          ? '250交易日复利'
                          : a.kind === '原生实际份额'
                            ? '250交易日复利 · 实际ETF'
                            : '实际日历年复利 · 指数理论',
                    },
                  ]}
                />
              </>
            ),
          },
          {
            key: 'targets',
            label: `原文数值逐项对照（${view.comparisons.length}）`,
            children: (
              <>
                <Space wrap className="hmm-filters">
                  <Select
                    aria-label="选择论文表格"
                    value={table}
                    onChange={setTable}
                    options={['all', ...new Set(view.comparisons.map((r) => r.table))].map((v) => ({
                      value: v,
                      label: v === 'all' ? '全部表格／图' : v,
                    }))}
                  />
                  <Select
                    aria-label="筛选数值状态"
                    value={comparisonFilter}
                    onChange={setComparisonFilter}
                    options={['all', ...Object.keys(view.counts)].map((v) => ({
                      value: v,
                      label: v === 'all' ? '全部状态' : `${status[v] ?? v} (${view.counts[v]})`,
                    }))}
                  />
                </Space>
                <Table<Comparison>
                  rowKey="id"
                  dataSource={comparisons}
                  size="small"
                  scroll={{ x: 1150 }}
                  pagination={{ pageSize: 12 }}
                  columns={[
                    {
                      title: '原文位置',
                      render: (_, r) => (
                        <>
                          {r.table} / {r.row}
                          <br />
                          PDF第{r.pdf_page}页
                        </>
                      ),
                    },
                    { title: '指标', dataIndex: 'metric' },
                    { title: '原文', dataIndex: 'displayed_value', render: number },
                    {
                      title: '本地',
                      render: (_, r) => (
                        <>
                          {number(r.local_value ?? r.diagnostic_local_value)}
                          {r.stable_label && (
                            <div>
                              稳定标签{' '}
                              {number(
                                r.stable_label.local_value ?? r.stable_label.diagnostic_local_value,
                              )}{' '}
                              · {status[r.stable_label.status] ?? r.stable_label.status}
                            </div>
                          )}
                        </>
                      ),
                    },
                    {
                      title: '本地减原文',
                      render: (_, r) =>
                        number(
                          r.difference_display_units ?? r.difference ?? r.diagnostic_difference,
                        ),
                    },
                    {
                      title: '核对状态',
                      render: (_, r) => (
                        <>
                          <Tag color={r.status === 'matched_display_precision' ? 'blue' : 'orange'}>
                            {status[r.status] ?? r.status}
                          </Tag>
                          {r.within_provisional_percentage_tolerance === true && (
                            <Tag color="green">暂定容差内</Tag>
                          )}
                          {r.uses_future_state_set && <Tag color="red">原文未来状态集</Tag>}
                        </>
                      ),
                    },
                    {
                      title: '可比性说明',
                      render: (_, r) => (
                        <>
                          {r.reason ??
                            (r.metric === 'annual_pct' && paper === 2
                              ? '本地标准CAGR，原文年化口径不一致'
                              : '显示容差内也不代表严格复现')}
                          {r.paper_convention_diagnostic && (
                            <div>
                              按论文表格推断的线性年化{' '}
                              {number(r.paper_convention_diagnostic.local_value)} ·{' '}
                              {r.paper_convention_diagnostic.within_provisional_half_point
                                ? '暂定容差内'
                                : '超出暂定容差'}
                            </div>
                          )}
                          {r.benchmark_grid && (
                            <div>
                              <strong>
                                {r.benchmark_grid.periods} 期基准采样值{' '}
                                {number(r.benchmark_grid.local_value)}
                              </strong>{' '}
                              · {r.benchmark_grid.matches_display ? '显示容差内' : '数值不同'}
                              <br />
                              {r.benchmark_grid.start} 至 {r.benchmark_grid.end}
                              <br />
                              {r.benchmark_grid.source}
                            </div>
                          )}
                        </>
                      ),
                    },
                  ]}
                />
              </>
            ),
          },
          ...(paper === 2
            ? [
                {
                  key: 'features',
                  label: '特征筛选与状态池',
                  children: (
                    <>
                      <Alert
                        type="info"
                        message="本地筛选没有特征满足全部12组有效评分；论文固定六特征分支单列，不替代本地筛选。"
                      />
                      <Table<Screen>
                        rowKey="feature"
                        dataSource={view.feature_screen}
                        size="small"
                        pagination={false}
                        scroll={{ x: 800 }}
                        columns={[
                          { title: '候选特征', dataIndex: 'feature' },
                          { title: '有效评分组数', render: (_, r) => `${r.valid_scores}/12` },
                          { title: '完整12组平均得分', dataIndex: 'score', render: number },
                          {
                            title: '有效组均值（仅诊断）',
                            dataIndex: 'available_case_score_diagnostic',
                            render: number,
                          },
                          { title: '本地入选', render: (_, r) => (r.selected ? '是' : '否') },
                          { title: '缺口', dataIndex: 'failure_reason' },
                        ]}
                      />
                      <Table
                        rowKey="row"
                        dataSource={view.pool_comparison}
                        pagination={false}
                        scroll={{ x: 650 }}
                        columns={[
                          { title: '原文行', dataIndex: 'row' },
                          {
                            title: '本地初始状态集',
                            render: (_, r) => r.local_initial_pool.join(', ') || '空集',
                          },
                          {
                            title: '本地期末状态集',
                            render: (_, r) => r.local_terminal_pool.join(', ') || '空集',
                          },
                          {
                            title: '未来信息',
                            render: (_, r) =>
                              r.future_information ? <Tag color="red">是 · 事后诊断</Tag> : '否',
                          },
                        ]}
                      />
                    </>
                  ),
                },
              ]
            : []),
        ]}
      />
    </div>
  );
}
