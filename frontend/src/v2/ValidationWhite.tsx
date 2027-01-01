import { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Collapse,
  Empty,
  Input,
  Select,
  Space,
  Spin,
  Table,
  Tag,
  Typography,
  type TableColumnsType,
} from 'antd';
import './validationWhite.css';

type Temperature = 'cold' | 'warm' | 'hot' | 'all';
type Horizon = 5 | 20 | 60;
type Coverage = {
  total: number;
  observed: number;
  statuses: Record<string, number>;
  mean_return: number | null;
  dates_with_returns?: number;
};
type Cohort = 'top_five' | 'other_qualified' | 'full_pool';
type Ic = { n: number; value: number | null; dates_with_ic?: number };
type Factors = Record<'strategy' | 'paired_strategy' | 'roa' | 'roa_pb', Ic>;
type Month = {
  date: string;
  asof: string;
  temperature: Temperature;
  pool: number;
  complete: number;
  qualified: number;
  target: string | null;
  audit_matched: boolean;
  cohorts: Record<Cohort, Coverage>;
  spread: number | null;
  ic: { full_pool: Factors; qualified: Factors };
};
type Group = {
  temperature: Temperature;
  months: number;
  matured: number;
  pool: number;
  complete: number;
  qualified: number;
  cohorts: Record<Cohort, Coverage>;
  spread: number | null;
  spread_months: number;
  ic: Month['ic'];
  changes: Record<string, Coverage>;
  left_pool: number;
};
type Warning = {
  trade_date: string;
  run_id: string;
  counts: Record<string, number>;
  blockers: string[];
  digest: string;
};
type Summary = {
  status: 'ready';
  result_sha256: string;
  methodology: Record<string, string>;
  source: {
    run_id: string;
    run_start: string;
    run_end: string;
    price_cutoff: string;
    files_verified: number;
    limitations: string[];
  };
  range: [string, string];
  months: Month[];
  groups: Group[];
  warnings: Warning[];
};
type Missing = { status: 'missing'; message: string; generation: string };
type Outcome = {
  status: string;
  end_date: string | null;
  return_pct?: number;
  open?: number;
  close?: number;
  shares?: number;
  pretax_cash?: number;
  action_dates?: string[];
  interim_paused_or_missing?: number;
};
type Stock = {
  code: string;
  rank: number | null;
  status: string;
  facts?: Record<string, number | null>;
  missing_facts?: string[];
  rejection?: string[];
  factor_score?: number | null;
  roa?: number | null;
  roa_pb?: number | null;
  pb_used?: number | null;
  cash_ratio?: number | null;
  change?: string;
  prior_rank?: number | null;
  rank_delta?: number | null;
  returns?: Record<Horizon, Outcome>;
};
type Detail = {
  date: string;
  result_sha256: string;
  start_window: string;
  close_window_end: string;
  previous_temperature: Temperature;
  temperature: Temperature;
  height: number;
  rebound: number;
  audit: { matched: boolean; original_top: string[] };
  migration: { previous_date: string | null; left_pool: string[] };
  rows: Stock[];
};

const API = '/api/v2/validation/white';
const temperatures: Record<Temperature, string> = {
  all: '全部温度',
  cold: '冷市',
  warm: '温市',
  hot: '热市',
};
const cohortNames: Record<Cohort, string> = {
  top_five: '前五名',
  other_qualified: '其余入围',
  full_pool: '全基础池',
};
const rowStates: Record<string, string> = {
  qualified: '合资格',
  rejected: '阈值未通过',
  missing_facts: '财务缺项',
  st: 'ST',
  other_board: '非主板',
  no_market: '缺少日线档案',
  paused_or_missing: '停牌或缺少当日日线',
};
const changes: Record<string, string> = {
  up: '名次上升',
  flat: '名次持平',
  down: '名次下降',
  entered_rank: '新入围',
  exited_rank: '退出入围',
  unranked: '连续未入围',
  new_pool: '新进基础池',
  missing_facts: '财务缺项',
  no_prior: '无相邻月',
};
const outcomes: Record<string, string> = {
  observed: '有效',
  unmatured: '未到期',
  missing_open: '缺开盘价',
  missing_close: '缺收盘价',
  open_paused_or_missing: '起点停牌或缺行情',
  close_paused_or_missing: '到期停牌或缺行情',
  unsupported_action: '特殊权益事件',
  missing_actions: '缺权益事件档案',
};
const fields: Record<string, string> = {
  pb_mrq: '原始 PB',
  quarterly_roa: '单季 ROA（%）',
  quarterly_roe: '单季 ROE（%）',
  quarterly_profit_growth: '净利润同比（%）',
  quarterly_adjusted_profit: '单季扣非归母净利润',
  quarterly_operating_inflow: '单季经营现金流入',
  report_period: '报告期',
  publication_date: '公告日',
  adjusted_profit: '扣非净利润',
  operating_inflow: '经营现金流入',
  roe: 'ROE',
  growth: '净利润同比',
  pb: 'PB',
  cash_ratio: '现金流入／扣非净利润',
};
const methodLabels: Record<string, string> = {
  schedule: '调仓日',
  decision: '决策时点',
  ranking: '排序规则',
  return: '收益口径',
  coverage: '样本覆盖',
  cohorts: '分组统计',
  ic: '因子对照',
  migration: '相邻月',
  scope: '研究范围',
};
const percent = (value?: number | null) => (value == null ? '—' : `${(value * 100).toFixed(2)}%`);
const valueText = (value?: number | null) => (value == null ? '—' : value.toFixed(3));
const coverageText = (value: Coverage) => `${value.observed}／${value.total}`;

async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, cache: 'no-store' });
  const value = await response.json();
  if (!response.ok) {
    throw Error(typeof value.detail === 'string' ? value.detail : '白马因子检验载入失败');
  }
  return value as T;
}

function ReturnChart({ months }: { months: Month[] }) {
  const series = [
    { key: 'top_five', color: '#215ba9' },
    { key: 'other_qualified', color: '#a15800' },
    { key: 'full_pool', color: '#367560' },
  ] as const;
  const data = months
    .flatMap((month) => series.map(({ key }) => month.cohorts[key].mean_return))
    .filter((value): value is number => value != null);
  if (!data.length)
    return (
      <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前筛选没有已到期的有效收益" />
    );
  const min = Math.min(-0.01, ...data);
  const max = Math.max(0.01, ...data);
  const w = 700,
    h = 200,
    left = 58,
    right = 21,
    top = 14,
    bottom = 29;
  const x = (i: number) =>
    months.length < 2 ? w / 2 : left + (i * (w - left - right)) / (months.length - 1);
  const y = (value: number) => top + ((max - value) * (h - top - bottom)) / (max - min);
  const labels = [...new Set([0, Math.floor((months.length - 1) / 2), months.length - 1])];
  return (
    <figure className="white-chart">
      <svg
        viewBox={`0 0 ${w} ${h}`}
        role="img"
        aria-label="各调仓日的前五、其余入围与全基础池平均远期收益"
      >
        {[max, 0, min].map((level) => (
          <g key={level}>
            <line
              x1={left}
              x2={w - right}
              y1={y(level)}
              y2={y(level)}
              stroke={level === 0 ? '#8293a7' : '#e2e8ee'}
            />
            <text x={left - 7} y={y(level) + 4} textAnchor="end">
              {percent(level)}
            </text>
          </g>
        ))}
        {labels.map((i) => (
          <text key={i} x={x(i)} y={h - 8} textAnchor="middle">
            {months[i].date.slice(0, 7)}
          </text>
        ))}
        {series.map(({ key, color }) => {
          let penDown = false;
          const path = months
            .map((month, i) => {
              const value = month.cohorts[key].mean_return;
              if (value == null) {
                penDown = false;
                return '';
              }
              const verb = penDown ? 'L' : 'M';
              penDown = true;
              return `${verb} ${x(i)} ${y(value)}`;
            })
            .join(' ');
          return (
            <g key={key} stroke={color}>
              <path d={path} fill="none" strokeWidth={2} />
              {months.map((month, i) => {
                const value = month.cohorts[key].mean_return;
                return value == null ? null : (
                  <circle key={month.date} cx={x(i)} cy={y(value)} r={2} fill={color}>
                    <title>
                      {month.date} · {cohortNames[key]} {percent(value)}
                    </title>
                  </circle>
                );
              })}
            </g>
          );
        })}
      </svg>
      <figcaption>
        {series.map(({ key, color }) => (
          <span key={key}>
            <i style={{ backgroundColor: color }} />
            {cohortNames[key]}
          </span>
        ))}
      </figcaption>
    </figure>
  );
}

function CohortSummary({ group }: { group: Group }) {
  return (
    <div className="white-kpis">
      {(Object.entries(group.cohorts) as [Cohort, Coverage][]).map(([key, item]) => (
        <div key={key}>
          <span>{cohortNames[key]}平均收益</span>
          <strong>{percent(item.mean_return)}</strong>
          <small>
            有效 {coverageText(item)} · {item.dates_with_returns} 期
          </small>
        </div>
      ))}
      <div>
        <span>前五减其余</span>
        <strong>{percent(group.spread)}</strong>
        <small>{group.spread_months} 期同月对照</small>
      </div>
    </div>
  );
}

function StockInfo({ row, horizon }: { row: Stock; horizon: Horizon }) {
  const result = row.returns?.[horizon];
  return (
    <div className="white-stock-detail">
      <dl>
        {Object.entries(row.facts ?? {}).map(([key, val]) => (
          <div key={key}>
            <dt>{fields[key]}</dt>
            <dd>
              {val == null
                ? '缺项'
                : key.endsWith('date') || key.endsWith('period')
                  ? val
                  : val.toLocaleString('zh-CN', { maximumFractionDigits: 4 })}
            </dd>
          </div>
        ))}
        <div>
          <dt>现金比</dt>
          <dd>{valueText(row.cash_ratio)}</dd>
        </div>
        <div>
          <dt>上月名次</dt>
          <dd>{row.prior_rank ?? '—'}</dd>
        </div>
        {result && (
          <>
            <div>
              <dt>到期日</dt>
              <dd>{result.end_date ?? '未到期'}</dd>
            </div>
            <div>
              <dt>开盘／到期收盘</dt>
              <dd>
                {valueText(result.open)}／{valueText(result.close)}
              </dd>
            </div>
            <div>
              <dt>期末股数／税前现金</dt>
              <dd>
                {valueText(result.shares)}／{valueText(result.pretax_cash)}
              </dd>
            </div>
            <div>
              <dt>期间停牌或缺行情</dt>
              <dd>{result.interim_paused_or_missing ?? '—'}</dd>
            </div>
            <div>
              <dt>权益事件日期</dt>
              <dd>{result.action_dates?.join('、') || '—'}</dd>
            </div>
          </>
        )}
      </dl>
      {!!row.rejection?.length && (
        <p>未达阈值 · {row.rejection.map((key) => fields[key]).join('、')}</p>
      )}
      {!!row.missing_facts?.length && (
        <p>缺少字段 · {row.missing_facts.map((key) => fields[key]).join('、')}</p>
      )}
    </div>
  );
}

function MonthDetail({ detail, horizon }: { detail: Detail; horizon: Horizon }) {
  const [code, setCode] = useState('');
  const [stockFilter, setStockFilter] = useState('pool');
  const stockRows = [...detail.rows]
    .filter(
      (row) =>
        row.code.includes(code.trim().toUpperCase()) &&
        (stockFilter === 'all' ||
          (stockFilter === 'pool' ? row.returns != null : row.status === stockFilter)),
    )
    .sort((a, b) => (a.rank ?? Infinity) - (b.rank ?? Infinity) || a.code.localeCompare(b.code));
  const columns: TableColumnsType<Stock> = [
    { title: '股票', dataIndex: 'code', width: 124 },
    { title: '名次', dataIndex: 'rank', width: 72, render: (value) => value ?? '—' },
    { title: '状态', dataIndex: 'status', width: 138, render: (state) => rowStates[state] },
    { title: '当期因子', dataIndex: 'factor_score', render: valueText },
    { title: 'PB', dataIndex: 'pb_used', render: valueText },
    { title: 'ROA', dataIndex: 'roa', render: valueText },
    { title: 'ROA/PB', dataIndex: 'roa_pb', render: valueText },
    {
      title: '相邻月',
      dataIndex: 'change',
      render: (state, row) =>
        state ? `${changes[state]}${row.rank_delta ? ` ${Math.abs(row.rank_delta)} 位` : ''}` : '—',
    },
    {
      title: `${horizon} 日收益`,
      width: 180,
      render: (_, row) => {
        const result = row.returns?.[horizon];
        return result?.status === 'observed'
          ? percent(result.return_pct)
          : result
            ? outcomes[result.status]
            : '—';
      },
    },
  ];
  return (
    <>
      <div className="white-detail-meta">
        <Tag color="green">前十、状态与财务查询已核对</Tag>
        <span>
          指数窗口 {detail.start_window} 至 {detail.close_window_end}
        </span>
        <span>
          温度 {temperatures[detail.previous_temperature]} → {temperatures[detail.temperature]}
        </span>
        <span>
          位置 {percent(detail.height)} · 60 日高位／220 日低位 {valueText(detail.rebound)}
        </span>
      </div>
      {detail.migration.previous_date && (
        <Typography.Paragraph type="secondary">
          相邻月 {detail.migration.previous_date} · {detail.migration.left_pool.length} 只离开基础池
        </Typography.Paragraph>
      )}
      <div className="white-controls">
        <label>
          股票代码
          <Input
            value={code}
            onChange={(event) => setCode(event.target.value)}
            placeholder="输入代码"
            allowClear
          />
        </label>
        <label>
          筛选股票
          <Select
            aria-label="筛选股票"
            value={stockFilter}
            onChange={setStockFilter}
            options={[
              { value: 'pool', label: '基础池' },
              { value: 'all', label: '全部 300 成分' },
              ...Object.entries(rowStates).map(([value, label]) => ({ value, label })),
            ]}
          />
        </label>
      </div>
      <Table
        columns={columns}
        rowKey="code"
        size="small"
        dataSource={stockRows}
        scroll={{ x: 1020 }}
        pagination={{ defaultPageSize: 15, showSizeChanger: false, size: 'small' }}
        expandable={{
          rowExpandable: (row) => !!row.facts,
          expandedRowRender: (row) => <StockInfo row={row} horizon={horizon} />,
        }}
        locale={{ emptyText: '没有匹配的股票' }}
      />
    </>
  );
}

export default function ValidationWhite() {
  const [summary, setSummary] = useState<Summary | Missing>();
  const [error, setError] = useState('');
  const [revision, setRevision] = useState(0);
  const [horizon, setHorizon] = useState<Horizon>(20);
  const [temperature, setTemperature] = useState<Temperature>('all');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [selected, setSelected] = useState('');
  const [detail, setDetail] = useState<Detail>();
  const [detailError, setDetailError] = useState('');
  const [scope, setScope] = useState<'full_pool' | 'qualified'>('full_pool');
  const params = new URLSearchParams({ horizon: String(horizon), temperature });
  if (start) params.set('start', start);
  if (end) params.set('end', end);
  const query = params.toString();
  const invalidDates = !!(start && end && start > end);
  const ready = summary?.status === 'ready' ? summary : undefined;
  const monthDate = ready?.months.some((month) => month.date === selected)
    ? selected
    : ready?.months[ready.months.length - 1]?.date;
  const digest = ready?.result_sha256;
  useEffect(() => {
    setError('');
    setSummary(undefined);
    if (invalidDates) return;
    const controller = new AbortController();
    read<Summary | Missing>(`${API}?${query}`, controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setSummary(value);
      })
      .catch((reason: Error) => {
        if (!controller.signal.aborted) setError(reason.message);
      });
    return () => controller.abort();
  }, [query, revision, invalidDates]);
  useEffect(() => {
    setDetailError('');
    setDetail(undefined);
    if (!monthDate) return;
    const controller = new AbortController();
    read<Detail>(`${API}/months/${monthDate}`, controller.signal)
      .then((value) => {
        if (controller.signal.aborted) return;
        if (value.result_sha256 !== digest) {
          setDetailError('研究缓存已更新，请重新载入当前结果。');
        } else {
          setDetail(value);
        }
      })
      .catch((reason: Error) => {
        if (!controller.signal.aborted) setDetailError(reason.message);
      });
    return () => controller.abort();
  }, [digest, monthDate]);
  const group = ready?.groups[0];
  const monthlyColumns: TableColumnsType<Month> = [
    {
      title: '调仓日',
      dataIndex: 'date',
      width: 125,
      render: (day) => (
        <Button
          type="link"
          size="small"
          onClick={() => {
            setSelected(day);
            document.getElementById('white-month-detail')?.scrollIntoView({ block: 'start' });
          }}
        >
          {day}
        </Button>
      ),
    },
    { title: '温度', dataIndex: 'temperature', render: (item: Temperature) => temperatures[item] },
    { title: '财务齐全／基础池', render: (_, month) => `${month.complete}／${month.pool}` },
    { title: '入围', dataIndex: 'qualified' },
    { title: '到期日', dataIndex: 'target', render: (item) => item ?? <Tag>未到期</Tag> },
    { title: '前五', render: (_, month) => percent(month.cohorts.top_five.mean_return) },
    { title: '其余入围', render: (_, month) => percent(month.cohorts.other_qualified.mean_return) },
    { title: '全池', render: (_, month) => percent(month.cohorts.full_pool.mean_return) },
    { title: 'Rank IC', render: (_, month) => valueText(month.ic[scope].strategy.value) },
  ];
  const stateColumns: TableColumnsType<Group> = [
    { title: '温度', dataIndex: 'temperature', render: (item: Temperature) => temperatures[item] },
    { title: '到期／调仓', render: (_, item) => `${item.matured}／${item.months}` },
    { title: '前五', render: (_, item) => percent(item.cohorts.top_five.mean_return) },
    { title: '其余入围', render: (_, item) => percent(item.cohorts.other_qualified.mean_return) },
    { title: '全池', render: (_, item) => percent(item.cohorts.full_pool.mean_return) },
    ...(
      [
        ['strategy', 'Rank IC'],
        ['paired_strategy', '同样本当期公式'],
        ['roa', '同样本 ROA'],
        ['roa_pb', '同样本 ROA/PB'],
      ] as const
    ).map(([key, title]) => ({
      title,
      render: (_: unknown, item: Group) => (
        <span title={`${item.ic[scope][key].n} 个有效配对`}>
          {valueText(item.ic[scope][key].value)}{' '}
          <small>({item.ic[scope][key].dates_with_ic}期)</small>
        </span>
      ),
    })),
  ];

  return (
    <section className="validation-white" aria-label="白马历史因子检验">
      <header className="white-heading">
        <div>
          <Typography.Title level={2}>白马历史因子检验</Typography.Title>
          <Typography.Text type="secondary">大 QMT 冻结样本 · 无成本个股假设收益</Typography.Text>
        </div>
        {ready && (
          <Space wrap>
            <Button href={`${API}/evidence`} download>
              证据 JSON
            </Button>
            <Button href={`${API}/results?${query}`} download>
              结果 JSON
            </Button>
          </Space>
        )}
      </header>
      {summary?.status === 'missing' ? (
        <Alert
          type="info"
          showIcon
          message={summary.message}
          description={
            <span>
              在本地用已归档的运行生成缓存。
              <code className="white-command">{summary.generation}</code>
            </span>
          }
          action={<Button onClick={() => setRevision((i) => i + 1)}>重新载入</Button>}
        />
      ) : (
        <>
          <div className="white-controls">
            <label>
              收益到期
              <Select
                aria-label="收益到期"
                value={horizon}
                onChange={setHorizon}
                options={[5, 20, 60].map((n) => ({ value: n, label: `${n} 个交易日` }))}
              />
            </label>
            <label>
              市场温度
              <Select
                aria-label="市场温度"
                value={temperature}
                onChange={setTemperature}
                options={Object.entries(temperatures).map(([value, label]) => ({ value, label }))}
              />
            </label>
            <label>
              起始调仓日
              <input type="date" value={start} onChange={(event) => setStart(event.target.value)} />
            </label>
            <label>
              结束调仓日
              <input type="date" value={end} onChange={(event) => setEnd(event.target.value)} />
            </label>
          </div>
          {invalidDates && <Alert type="warning" showIcon message="开始日期不能晚于结束日期" />}
          {error && (
            <Alert
              type="error"
              showIcon
              message={error}
              action={<Button onClick={() => setRevision((i) => i + 1)}>重试</Button>}
            />
          )}
          {!summary && !error && !invalidDates && <Spin aria-label="正在载入白马因子结果" />}
          {ready && group && (
            <>
              <div className="white-source">
                {ready.range[0]} 至 {ready.range[1]} · 行情截止 {ready.source.price_cutoff} · 摘要{' '}
                {ready.result_sha256.slice(0, 12)}
              </div>
              {!ready.months.length ? (
                <Empty description="该日期和温度没有匹配的月调截面" />
              ) : (
                <>
                  <CohortSummary group={group} />
                  <Card size="small" title="各期分层收益">
                    <ReturnChart months={ready.months} />
                    <Table
                      columns={monthlyColumns}
                      dataSource={[...ready.months].reverse()}
                      rowKey="date"
                      size="small"
                      scroll={{ x: 820 }}
                      pagination={{ defaultPageSize: 8, showSizeChanger: false, size: 'small' }}
                    />
                  </Card>
                  <Card
                    size="small"
                    title="市场温度与因子对照"
                    extra={
                      <Select
                        aria-label="Rank IC 样本范围"
                        value={scope}
                        onChange={setScope}
                        options={[
                          { value: 'full_pool', label: '全基础池' },
                          { value: 'qualified', label: '仅入围' },
                        ]}
                      />
                    }
                  >
                    <Table
                      columns={stateColumns}
                      dataSource={ready.groups.filter((row) => row.months > 0)}
                      rowKey="temperature"
                      size="small"
                      scroll={{ x: 870 }}
                      pagination={false}
                    />
                  </Card>
                  <Card title="股票覆盖与相邻月变动" size="small">
                    <div className="white-coverage">
                      <span>有效收益 {coverageText(group.cohorts.full_pool)}</span>
                      <span>
                        财务齐全 {group.complete}／{group.pool}
                      </span>
                      <span>
                        到期截面 {group.matured}／{group.months}
                      </span>
                      {Object.entries(group.cohorts.full_pool.statuses)
                        .filter(([key]) => key !== 'observed')
                        .map(([key, count]) => (
                          <span key={key}>
                            {outcomes[key]} {count}
                          </span>
                        ))}
                    </div>
                    <Table
                      columns={[
                        { title: '相邻月状态', dataIndex: 'label' },
                        { title: '有效／总数', render: (_, entry) => coverageText(entry.value) },
                        {
                          title: '平均收益',
                          render: (_, entry) => percent(entry.value.mean_return),
                        },
                        { title: '有效期数', render: (_, entry) => entry.value.dates_with_returns },
                      ]}
                      dataSource={Object.entries(group.changes)
                        .filter(([, value]) => value.total > 0)
                        .map(([key, value]) => ({ key, label: changes[key], value }))}
                      size="small"
                      pagination={false}
                      scroll={{ x: 460 }}
                    />
                    <Typography.Text type="secondary">
                      离开基础池 {group.left_pool} 只次，未计算当月远期收益。
                    </Typography.Text>
                  </Card>
                  <Card id="white-month-detail" title="月调截面明细" size="small">
                    <div className="white-controls">
                      <label>
                        调仓日
                        <Select
                          aria-label="明细调仓日"
                          value={monthDate}
                          onChange={setSelected}
                          options={[...ready.months].reverse().map((month) => ({
                            value: month.date,
                            label: `${month.date} · ${temperatures[month.temperature]}`,
                          }))}
                        />
                      </label>
                    </div>
                    {detailError && (
                      <Alert
                        type="error"
                        showIcon
                        message={detailError}
                        action={<Button onClick={() => setRevision((i) => i + 1)}>重试</Button>}
                      />
                    )}
                    {detail && detail.date === monthDate && detail.result_sha256 === digest ? (
                      <MonthDetail key={detail.date} detail={detail} horizon={horizon} />
                    ) : (
                      !detailError && <Spin aria-label="正在载入月调明细" />
                    )}
                  </Card>
                </>
              )}
              <Collapse
                items={[
                  {
                    key: 'method',
                    label: '计算口径与冻结证据',
                    children: (
                      <>
                        <dl className="white-method">
                          {Object.entries(ready.methodology).map(([key, text]) => (
                            <div key={key}>
                              <dt>{methodLabels[key]}</dt>
                              <dd>{text}</dd>
                            </div>
                          ))}
                        </dl>
                        <p>
                          运行 {ready.source.run_id} · 核验 {ready.source.files_verified} 个冻结文件
                        </p>
                        <ul>
                          {ready.source.limitations.map((text) => (
                            <li key={text}>{text}</li>
                          ))}
                        </ul>
                      </>
                    ),
                  },
                  {
                    key: 'warnings',
                    label: `盘后预警观察（${ready.warnings.length} 个日期）`,
                    children: (
                      <>
                        <p>盘后观察单独保存，仅供核对当日覆盖与预警原因。</p>
                        {ready.warnings.length ? (
                          ready.warnings.map((item) => (
                            <div className="white-warning" key={item.digest}>
                              <strong>{item.trade_date}</strong> <Tag color="gold">预警</Tag>
                              <p>
                                财务齐全 {item.counts.complete}／{item.counts.base} · 入围{' '}
                                {item.counts.ranked} · 摘要 {item.digest.slice(0, 12)}
                              </p>
                              <ul>
                                {item.blockers.map((blocker) => (
                                  <li key={blocker}>{blocker}</li>
                                ))}
                              </ul>
                            </div>
                          ))
                        ) : (
                          <Empty
                            image={Empty.PRESENTED_IMAGE_SIMPLE}
                            description="当前缓存没有导入盘后预警底稿"
                          />
                        )}
                      </>
                    ),
                  },
                ]}
              />
            </>
          )}
        </>
      )}
    </section>
  );
}
