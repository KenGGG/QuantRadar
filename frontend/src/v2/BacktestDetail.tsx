import { lazy, Suspense, useEffect, useState, useMemo } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  DatePicker,
  Dropdown,
  Select,
  Slider,
  Space,
  Table,
  Tag,
} from 'antd';
import dayjs from 'dayjs';
import { parseCSV, number, Row } from './reportData';
import { statistics, observations, rolling, convention } from './analytics';

const Editor = lazy(() => import('./CodeEditor'));

type Run = {
  id: string;
  status: string;
  revision_id: string;
  created_at: string;
  started_at?: string;
  finished_at?: string;
  error?: string;
  request: {
    strategy_name: string;
    start_date: string;
    end_date: string;
    initial_cash: number;
    frequency: string;
    data_mode?: string;
    execution_model?: string;
  };
  effective?: {
    engine_policy?: { strict_data?: boolean };
    volume_audit?: { checks: number; limited: number; zero_limit: number; omitted: number };
  };
};
type Props = {
  run: Run;
  logs: string;
  artifacts: { name: string; bytes: number }[];
  busy: boolean;
  onRestore: () => void;
  onReplay: () => void;
  onStop: () => void;
};
const primary = ['收益概述', '交易详情', '每日持仓&收益', '日志输出', '性能分析', '策略代码'];
const secondary = [
  '策略收益',
  '基准收益',
  '阿尔法',
  '贝塔',
  '夏普比率',
  '索提诺比率',
  '信息比率',
  '波动率',
  '基准波动率',
  '最大回撤',
];
const metrics = [
  '策略收益',
  '策略年化收益',
  '超额收益',
  '基准收益',
  '阿尔法',
  '贝塔',
  '夏普比率',
  '胜率',
  '盈亏比',
  '最大回撤',
  '索提诺比率',
  '日均超额收益',
  '超额收益最大回撤',
  '超额收益夏普比率',
  '日胜率',
  '盈利次数',
  '亏损次数',
  '信息比率',
  '策略波动率',
  '基准波动率',
  '最大回撤区间',
];
const status: Record<string, string> = {
  SUCCEEDED: '回测完成',
  RUNNING: '回测中',
  QUEUED: '排队中',
  FAILED: '回测失败',
  CANCELLED: '已停止',
  INTERRUPTED: '已中断',
};
export function Curve({ rows }: { rows: Row[] }) {
  const [from, setFrom] = useState(''),
    [to, setTo] = useState(''),
    [excess, setExcess] = useState(false),
    [log, setLog] = useState(false),
    [hover, setHover] = useState<number | null>(null);
  const visible = rows.filter(
    (r) => (!from || r.date.slice(0, 10) >= from) && (!to || r.date.slice(0, 10) <= to),
  );
  const series = [
    { key: 'returns_pct', label: '策略收益', color: '#3e79bd' },
    { key: 'benchmark_returns_pct', label: '基准收益', color: '#c94843' },
    ...(excess ? [{ key: 'excess_returns_pct', label: '超额收益', color: '#ef9b38' }] : []),
  ];
  const transform = (v: number) => (log ? Math.log1p(v / 100) : v);
  const values = visible.flatMap((r) =>
    series
      .map((s) => number(r[s.key]))
      .filter((v): v is number => v !== null && (!log || v > -100))
      .map(transform),
  );
  const low = Math.min(0, ...values),
    high = Math.max(log ? Math.log1p(0.01) : 1, ...values),
    x = (i: number) => 50 + (i * 920) / Math.max(1, visible.length - 1),
    y = (v: number) => 220 - ((transform(v) - low) * 190) / (high - low);
  const line = (key: string) =>
    visible
      .map((r, i) => {
        const v = number(r[key]);
        return v === null || (log && v <= -100) ? null : { i, v };
      })
      .reduce(
        (a, p, i, all) => (p ? a + `${i === 0 || !all[i - 1] ? 'M' : 'L'}${x(p.i)},${y(p.v)} ` : a),
        '',
      );
  const assetMax = Math.max(
    1,
    ...visible.flatMap((r) => [
      Math.abs(number(r.positions_value) ?? 0),
      Math.abs(number(r.cash) ?? 0),
    ]),
  );
  const fmt = (v: unknown, suffix = '') => {
    const n = number(v);
    return n === null ? '—' : n.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) + suffix;
  };
  const bars = (key: string, base: number, color: string, signed = false) => {
    const max = ['positions_value', 'cash'].includes(key)
      ? assetMax
      : Math.max(1, ...visible.map((r) => Math.abs(number(r[key]) ?? 0)));
    return visible.map((r, i) => {
      const v = number(r[key]) ?? 0;
      return (
        <line
          key={i}
          x1={x(i)}
          x2={x(i)}
          y1={base}
          y2={base - (v / max) * 40}
          stroke={signed && v < 0 ? '#8055af' : color}
          strokeWidth={Math.max(0.6, Math.min(3, 800 / visible.length))}
        />
      );
    });
  };
  const selected = hover === null ? null : (visible[hover] ?? null);
  const startIndex = from ? rows.findIndex((r) => r.date.slice(0, 10) >= from) : 0;
  const endIndex = to
    ? rows.reduce((last, r, i) => (r.date.slice(0, 10) <= to ? i : last), -1)
    : rows.length - 1;
  const bounds: [number, number] = [Math.max(0, startIndex), Math.max(0, endIndex)];
  const overviewValues = rows
    .flatMap((r) => [number(r.returns_pct), number(r.benchmark_returns_pct)])
    .filter((v): v is number => v !== null);
  const overviewLow = Math.min(0, ...overviewValues),
    overviewHigh = Math.max(1, ...overviewValues);
  const overviewLine = (key: string) =>
    rows
      .map((r, i) => {
        const v = number(r[key]);
        return v === null ? null : { i, v };
      })
      .reduce(
        (path, p, i, a) =>
          p
            ? path +
              `${i === 0 || !a[i - 1] ? 'M' : 'L'}${(p.i * 1000) / Math.max(1, rows.length - 1)},${45 - ((p.v - overviewLow) * 40) / (overviewHigh - overviewLow)} `
            : path,
        '',
      );
  function changeRange(v: number[]) {
    setFrom(rows[v[0]].date.slice(0, 10));
    setTo(rows[v[1]].date.slice(0, 10));
    setHover(null);
  }

  return (
    <div className="jq-chart">
      <Space wrap>
        <span>缩放：</span>
        {['1个月', '3个月', '6个月', '1年', '全部'].map((label, i) => (
          <Button
            size="small"
            key={label}
            onClick={() => {
              setFrom(
                i === 4 || !rows.length
                  ? ''
                  : dayjs(rows[rows.length - 1]?.date)
                      .subtract([1, 3, 6, 12][i], 'month')
                      .format('YYYY-MM-DD'),
              );
              setTo('');
              setHover(null);
            }}
          >
            {label}
          </Button>
        ))}
        {series.map((s) => (
          <span key={s.key} style={{ color: s.color }}>
            ■ {s.label}
          </span>
        ))}
        <Checkbox checked={log} onChange={(e) => setLog(e.target.checked)}>
          对数轴
        </Checkbox>
        <Checkbox checked={excess} onChange={(e) => setExcess(e.target.checked)}>
          超额收益
        </Checkbox>
        <DatePicker
          size="small"
          placeholder="开始日期"
          value={from ? dayjs(from) : null}
          disabledDate={(d) => !!to && d.format('YYYY-MM-DD') > to}
          onChange={(d) => {
            setFrom(d?.format('YYYY-MM-DD') ?? '');
            setHover(null);
          }}
        />
        <DatePicker
          size="small"
          placeholder="结束日期"
          value={to ? dayjs(to) : null}
          disabledDate={(d) => !!from && d.format('YYYY-MM-DD') < from}
          onChange={(d) => {
            setTo(d?.format('YYYY-MM-DD') ?? '');
            setHover(null);
          }}
        />
      </Space>
      {!visible.length ? (
        <div className="jq-empty">所选区间暂无原生收益记录</div>
      ) : (
        <>
          <svg
            className="jq-main-curve"
            viewBox="0 0 1020 460"
            role="img"
            aria-label="策略和基准收益、每日盈亏及持仓市值"
            onMouseLeave={() => setHover(null)}
            onMouseMove={(e) => {
              const box = e.currentTarget.getBoundingClientRect();
              setHover(
                Math.max(
                  0,
                  Math.min(
                    visible.length - 1,
                    Math.round(
                      ((((e.clientX - box.left) / box.width) * 1020 - 50) / 920) *
                        (visible.length - 1),
                    ),
                  ),
                ),
              );
            }}
          >
            {Array.from({ length: 6 }, (_, i) => {
              const v = low + ((high - low) * i) / 5;
              return (
                <g key={i}>
                  <line x1="50" x2="970" y1={220 - i * 38} y2={220 - i * 38} stroke="#dce1e7" />
                  <text x="975" y={224 - i * 38}>
                    {log ? (Math.expm1(v) * 100).toFixed(0) : v.toFixed(0)}%
                  </text>
                </g>
              );
            })}
            {series.map((s) => (
              <path key={s.key} d={line(s.key)} fill="none" stroke={s.color} strokeWidth="1.8" />
            ))}
            <text x="50" y="250">
              每日盈亏（元）
            </text>
            <line x1="50" x2="970" y1="300" y2="300" stroke="#cbd3df" />
            {bars('daily_pnl', 300, '#7caa32', true)}
            <text x="50" y="360">
              持仓市值 / 现金（元）
            </text>
            {bars('positions_value', 410, '#12afd2')}
            {bars('cash', 410, '#f08a35')}
            {[0, 0.25, 0.5, 0.75, 1]
              .filter(
                (t, i, a) =>
                  a.findIndex(
                    (v) =>
                      Math.round(v * (visible.length - 1)) === Math.round(t * (visible.length - 1)),
                  ) === i,
              )
              .map((t) => {
                const i = Math.round(t * (visible.length - 1));
                return (
                  <text key={t} x={x(i)} y="445" textAnchor="middle">
                    {visible[i].date}
                  </text>
                );
              })}
            {selected && hover !== null && (
              <line
                x1={x(hover)}
                x2={x(hover)}
                y1="25"
                y2="420"
                stroke="#8797ac"
                strokeDasharray="4 4"
              />
            )}
            {selected && hover !== null && (
              <g
                className="jq-curve-tooltip"
                transform={`translate(${Math.min(790, Math.max(50, x(hover) + 12))},35)`}
                pointerEvents="none"
              >
                <rect width="180" height={excess ? 95 : 75} rx="4" fill="white" stroke="#c8d3df" />
                <text x="12" y="20" style={{ fill: '#344b63', fontSize: 12, fontWeight: 600 }}>
                  {selected.date.slice(0, 10)}
                </text>
                {series.map((s, i) => (
                  <text key={s.key} x="12" y={42 + i * 20} style={{ fill: s.color, fontSize: 12 }}>
                    ● {s.label}：{fmt(selected[s.key], '%')}
                  </text>
                ))}
              </g>
            )}
          </svg>
          <div className="jq-time-navigator" aria-label="全周期收益与缩放">
            <div className="jq-navigator-label">
              <span>全周期概览 · 拖动两端缩放，拖动选区平移</span>
              <strong>
                {visible[0]?.date.slice(0, 10)} — {visible[visible.length - 1]?.date.slice(0, 10)}
              </strong>
            </div>
            <div className="jq-navigator-track">
              <svg viewBox="0 0 1000 50" preserveAspectRatio="none" aria-hidden="true">
                {series
                  .filter((s) => s.key !== 'excess_returns_pct')
                  .map((s) => (
                    <path
                      key={s.key}
                      d={overviewLine(s.key)}
                      fill="none"
                      stroke={s.color}
                      strokeWidth="1"
                    />
                  ))}
                <rect
                  x="0"
                  y="0"
                  width={(bounds[0] * 1000) / Math.max(1, rows.length - 1)}
                  height="50"
                  fill="#e4eaf2"
                  opacity=".65"
                />
                <rect
                  x={(bounds[1] * 1000) / Math.max(1, rows.length - 1)}
                  y="0"
                  width={1000 - (bounds[1] * 1000) / Math.max(1, rows.length - 1)}
                  height="50"
                  fill="#e4eaf2"
                  opacity=".65"
                />
              </svg>
              <Slider
                range={{ draggableTrack: true }}
                min={0}
                max={Math.max(1, rows.length - 1)}
                disabled={rows.length < 2}
                value={bounds}
                onChange={changeRange}
                tooltip={{ formatter: (i) => rows[i ?? 0]?.date.slice(0, 10) }}
                ariaLabelForHandle={['缩放开始日期', '缩放结束日期']}
              />
            </div>
            <div className="jq-navigator-dates">
              <span>{rows[0]?.date.slice(0, 10)}</span>
              <span>{rows[rows.length - 1]?.date.slice(0, 10)}</span>
            </div>
          </div>
          <div className="jq-chart-caption">
            <strong>{selected?.date ?? '移动鼠标查看每日数据'}</strong>
            {selected ? (
              <>
                {series.map((s) => (
                  <span key={s.key} style={{ color: s.color }}>
                    {s.label} {fmt(selected[s.key], '%')}
                  </span>
                ))}
                <span>每日盈亏 {fmt(selected.daily_pnl)} 元</span>
                <span>持仓 {fmt(selected.positions_value)} 元</span>
                <span>现金 {fmt(selected.cash)} 元</span>
              </>
            ) : (
              <>
                <span style={{ color: '#12afd2' }}>■ 持仓市值</span>
                <span style={{ color: '#f08a35' }}>■ 现金</span>
                <span>持仓与现金使用同一刻度</span>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
function DataTable({ rows, holdings = false }: { rows: Row[]; holdings?: boolean }) {
  const defaults = holdings
    ? ['code', 'amount', 'price', 'value', 'floating_pnl']
    : ['时间', '标的', '方向', '数量', '价格', '金额', '总费用'];
  const [columns, setColumns] = useState(defaults),
    [group, setGroup] = useState(false),
    [date, setDate] = useState<string>();
  const labels: Record<string, string> = {
    date: '日期',
    code: '标的',
    amount: '数量',
    closeable_amount: '可用数量',
    avg_cost: '持仓成本',
    acc_avg_cost: '累计成本',
    price: '收盘价',
    value: '市值',
    floating_pnl: '浮动盈亏',
    floating_pnl_pct: '浮动盈亏率',
    cash: '现金',
    positions_value: '持仓市值',
    total_value: '总权益',
    daily_positions_value: '当日持仓市值',
    daily_total_market_value: '当日市值',
    daily_floating_pnl: '当日浮动盈亏',
  };
  const keys = Object.keys(rows[0] ?? {}),
    dateKey = holdings ? 'date' : '时间',
    dates = [...new Set(rows.map((r) => r[dateKey]?.slice(0, 10)))].filter(Boolean);
  const filtered = date ? rows.filter((r) => r[dateKey]?.startsWith(date)) : rows;
  const tableColumns = [...(holdings ? ['date'] : []), ...columns]
    .filter((k, i, a) => a.indexOf(k) === i && keys.includes(k))
    .map((k) => ({
      title: labels[k] ?? k,
      dataIndex: k,
      key: k,
      width: k === '标的' || k === 'code' ? 180 : 145,
      sorter: (a: Row, b: Row) => {
        const an = number(a[k]),
          bn = number(b[k]);
        return an !== null && bn !== null ? an - bn : a[k].localeCompare(b[k]);
      },
      render: (v: string) => {
        const n = number(v);
        return !['code', 'date', '时间', '标的'].includes(k) && n !== null
          ? n.toLocaleString(undefined, { maximumFractionDigits: 4 })
          : v || '—';
      },
    }));
  return (
    <>
      <div className="jq-table-tools">
        <Checkbox.Group
          options={keys
            .filter((k) => k !== 'date')
            .map((k) => ({ label: labels[k] ?? k, value: k }))}
          value={columns}
          onChange={(v) => setColumns(v as string[])}
        />
        <Space>
          <Select
            allowClear
            placeholder="全部日期"
            value={date}
            style={{ width: 150 }}
            options={dates.map((d) => ({ label: d, value: d }))}
            onChange={setDate}
          />
          <Button onClick={() => setGroup(!group)}>{group ? '取消按日分组' : '按日分组'}</Button>
        </Space>
      </div>
      {group ? (
        <Table
          size="small"
          rowKey="date"
          dataSource={dates
            .filter((d) => !date || d === date)
            .map((d) => ({
              date: d,
              count: filtered.filter((r) => r[dateKey]?.startsWith(d)).length,
            }))}
          columns={[
            { title: '日期', dataIndex: 'date' },
            { title: holdings ? '持仓数' : '成交数', dataIndex: 'count' },
          ]}
          expandable={{
            expandedRowRender: (r) => (
              <Table
                size="small"
                rowKey={(_, i) => String(i)}
                columns={tableColumns}
                dataSource={filtered.filter((x) => x[dateKey]?.startsWith(r.date))}
                pagination={{ pageSize: 20 }}
                scroll={{ x: 'max-content' }}
              />
            ),
          }}
          pagination={{ pageSize: 20 }}
        />
      ) : (
        <Table
          size="small"
          rowKey={(_, i) => String(i)}
          columns={tableColumns}
          dataSource={filtered}
          pagination={{ pageSize: 50, showSizeChanger: true, showTotal: (n) => `共 ${n} 条` }}
          scroll={{ x: 'max-content', y: 540 }}
        />
      )}
    </>
  );
}
export function BacktestDetail({ run, logs, artifacts, busy, onRestore, onReplay, onStop }: Props) {
  const [tab, setTab] = useState('收益概述'),
    [data, setData] = useState<{
      [csv: `${string}.csv`]: Row[] | undefined;
      'metrics.json'?: { meta?: { initial_total_value?: number; runtime_seconds?: number } };
      'data_preparation.json'?: { seconds?: number; cache_hit?: boolean };
      revision?: { revision: number; source: string; source_hash: string };
    }>({}),
    [error, setError] = useState(''),
    [loading, setLoading] = useState(true),
    [errorsOnly, setErrorsOnly] = useState(false);
  const signature = artifacts.map((a) => a.name + ':' + a.bytes).join('|');
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setData({});
    setError('');
    const names = [
      'metrics.json',
      'daily_records.csv',
      'daily_positions.csv',
      'trades.csv',
      'monthly_returns.csv',
      'risk_metrics.csv',
      'data_preparation.json',
    ];
    Promise.all(
      names
        .filter((n) => artifacts.some((a) => a.name === n))
        .map(async (n) => {
          const response = await fetch(`/api/v2/runs/${run.id}/artifacts/${n}`);
          if (!response.ok) throw Error(`无法读取 ${n}`);
          const text = await response.text();
          return [n, n.endsWith('.csv') ? parseCSV(text) : JSON.parse(text)];
        }),
    )
      .then(async (pairs) => {
        const response = await fetch('/api/v2/revisions/' + run.revision_id);
        if (!response.ok) throw Error('无法读取历史策略修订');
        pairs.push(['revision', await response.json()]);
        if (!cancelled) setData(Object.fromEntries(pairs));
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [run.id, run.revision_id, signature]);
  const native = data['metrics.json'] ?? {},
    meta = native.meta ?? {};
  const points = useMemo(() => observations(data['daily_records.csv'] ?? []), [data]);
  const values = useMemo(() => statistics(points, data['trades.csv'] ?? []), [points, data]);
  const windows = useMemo(() => rolling(points, tab), [points, tab]);
  const value = (label: string) => {
    const v = values[label];
    return v === undefined || v === null
      ? '—'
      : typeof v === 'number'
        ? `${v.toLocaleString(undefined, { maximumFractionDigits: 4 })}${['策略收益', '策略年化收益', '超额收益', '基准收益', '最大回撤', '日均超额收益', '超额收益最大回撤'].includes(label) ? '%' : ''}`
        : String(v);
  };
  const daily: Row[] = (data['daily_records.csv'] ?? []).map((r: Row, i: number, a: Row[]) => ({
    ...r,
    excess_returns_pct: String(
      (number(r.benchmark_returns_pct) !== null && Number(r.benchmark_returns_pct) > -100
        ? (1 + Number(r.returns_pct) / 100) / (1 + Number(r.benchmark_returns_pct) / 100) - 1
        : NaN) * 100,
    ),
    daily_pnl: String(
      Number(r.total_value) -
        Number(i ? a[i - 1].total_value : (meta.initial_total_value ?? run.request.initial_cash)),
    ),
  }));
  const seconds = run.started_at
    ? Math.max(
        0,
        (dayjs(run.finished_at ?? new Date()).valueOf() - dayjs(run.started_at).valueOf()) / 1000,
      )
    : null;
  const prep = data['data_preparation.json'];
  function exportApplicationMetrics() {
    const url = URL.createObjectURL(
      new Blob(
        [
          JSON.stringify(
            { run_id: run.id, revision_id: run.revision_id, convention, statistics: values },
            null,
            2,
          ),
        ],
        { type: 'application/json;charset=utf-8' },
      ),
    );
    const a = document.createElement('a');
    a.href = url;
    a.download = `application_metrics_${run.id.slice(0, 8)}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <div className="jq-detail">
      <div className="jq-detail-heading">
        <div>
          <span className="jq-eyebrow">回测详情</span>
          <h2>{run.request.strategy_name}</h2>
        </div>
        <span className="jq-run-id">任务 {run.id.slice(0, 8)}</span>
      </div>
      <div className="jq-settings">
        <Space wrap>
          <span>
            设置：{run.request.start_date} 至 {run.request.end_date}
          </span>
          <span>￥{run.request.initial_cash.toLocaleString()}</span>
          <span>{run.request.frequency === 'day' ? '每天' : '每分钟'}</span>
          <span>
            状态：
            <Tag
              color={
                run.status === 'SUCCEEDED' ? 'green' : run.status === 'FAILED' ? 'red' : 'blue'
              }
            >
              {status[run.status] ?? run.status}
            </Tag>
            {seconds !== null && `实际耗时 ${seconds.toFixed(1)} 秒`}
          </span>
          <Tag>Python3</Tag>
        </Space>
        <Space wrap>
          {['RUNNING', 'QUEUED'].includes(run.status) && (
            <Button danger onClick={onStop}>
              停止回测
            </Button>
          )}
          {run.status === 'SUCCEEDED' &&
            ['prepared', 'record'].includes(run.request.data_mode ?? '') &&
            run.effective?.engine_policy?.strict_data && (
              <Button loading={busy} onClick={onReplay}>
                离线回放
              </Button>
            )}
          <Button onClick={onRestore}>恢复代码与参数</Button>
          {run.status === 'SUCCEEDED' && (
            <Button href="/?section=validation&view=robustness">策略验证</Button>
          )}
          {artifacts.some((a) => a.name === 'standard_report.html') && (
            <Button href={`/api/v2/runs/${run.id}/report`} target="_blank">
              原生报告
            </Button>
          )}
          <Dropdown
            menu={{
              onClick: (e) => {
                if (e.key === 'application-metrics') exportApplicationMetrics();
              },
              items: [
                {
                  key: 'application-metrics',
                  label: '应用指标 JSON',
                  disabled: loading || !points.length,
                },
                { type: 'divider' },
                ...artifacts
                  .map((a) =>
                    a.name === 'prepared_archive.json' ? { ...a, name: 'frozen_data.zip' } : a,
                  )
                  .map((a) => ({
                    key: a.name,
                    label: (
                      <a href={`/api/v2/runs/${run.id}/artifacts/${encodeURIComponent(a.name)}`}>
                        {a.name}
                      </a>
                    ),
                  })),
              ],
            }}
            disabled={!artifacts.length}
          >
            <Button>导出 ▾</Button>
          </Dropdown>
        </Space>
      </div>
      {run.request.execution_model === 'daily_open_approximation' && (
        <Alert
          type="warning"
          showIcon
          message="日线近似回测 · 按开盘价模拟成交"
          description="盘中回调按当日开盘价模拟，日终按收盘价估值。日线有无成交用于近似交易状态，全天量用于限制委托，不能验证开盘时的流动性。财报按公告日对齐，完整假设见 approximation.json。"
        />
      )}
      {run.effective?.volume_audit && run.effective.volume_audit.checks > 0 && (
        <Alert
          type={run.effective.volume_audit.limited ? 'warning' : 'info'}
          showIcon
          message={
            <Space wrap>
              <span>
                日线成交量约束 · 检查 {run.effective.volume_audit.checks} 次，
                限量 {run.effective.volume_audit.limited} 次，其中上限为零 {run.effective.volume_audit.zero_limit} 次。
                数量检查发生在最终撮合前。
              </span>
              {artifacts.some((a) => a.name === 'volume_audit.json') && (
                <a href={`/api/v2/runs/${run.id}/artifacts/volume_audit.json`} download>
                  导出核对记录{run.effective.volume_audit.omitted > 0 ? '（明细限前 200 条）' : ''}
                </a>
              )}
            </Space>
          }
        />
      )}
      <div className="jq-body">
        <aside className="jq-sidebar" aria-label="回测详情栏目">
          <div className="jq-nav-label">回测结果</div>
          {primary.map((t, i) => (
            <button
              key={t}
              aria-current={t === tab ? 'page' : undefined}
              className={t === tab ? 'selected' : ''}
              onClick={() => setTab(t)}
            >
              <span>{['￥', '▤', '▥', '▣', '◔', '⌘'][i]}</span>
              {t}
            </button>
          ))}
          <hr />
          <div className="jq-nav-label">风险指标</div>
          {secondary.map((t) => (
            <button
              key={t}
              aria-current={t === tab ? 'page' : undefined}
              className={t === tab ? 'selected' : ''}
              onClick={() => setTab(t)}
            >
              <span>•</span>
              {t}
            </button>
          ))}
        </aside>
        <section className="jq-panel">
          <h3>
            {tab}
            {loading && <small> · 正在读取回测产物…</small>}
          </h3>
          {run.error && <Alert type="error" message={run.error} />}{' '}
          {error && <Alert type="error" message={error} />}{' '}
          {tab === '收益概述' && (
            <>
              <div className="jq-metrics">
                {metrics.map((m) => (
                  <div
                    key={m}
                    className={metrics.indexOf(m) < 4 ? 'jq-headline-metric' : undefined}
                  >
                    <label
                      title={
                        m === '日均超额收益'
                          ? '超额净值的日收益均值。API文档累计增量口径另存于应用指标JSON。'
                          : ['胜率', '盈亏比'].includes(m)
                            ? '按卖出成交的毛损益统计，不扣手续费。盈亏比为总盈利额/总亏损额。'
                            : undefined
                      }
                    >
                      {m}
                    </label>
                    <strong
                      className={
                        ['策略收益', '策略年化收益', '超额收益', '基准收益'].includes(m)
                          ? Number(values[m]) >= 0
                            ? 'positive'
                            : 'negative'
                          : ''
                      }
                    >
                      {value(m)}
                    </strong>
                  </div>
                ))}
              </div>
              <Curve key={run.id} rows={daily} />
              <p className="jq-note">
                {convention} 应用计算不覆盖原生报告；零分母或数据不足显示“—”。
              </p>
            </>
          )}
          {tab === '交易详情' && (
            <DataTable key={'trades' + run.id} rows={data['trades.csv'] ?? []} />
          )}{' '}
          {tab === '每日持仓&收益' && (
            <DataTable
              key={'positions' + run.id}
              holdings
              rows={data['daily_positions.csv'] ?? []}
            />
          )}{' '}
          {tab === '日志输出' && (
            <>
              <div className="jq-table-tools">
                <Checkbox checked={errorsOnly} onChange={(e) => setErrorsOnly(e.target.checked)}>
                  仅错误 / 警告日志
                </Checkbox>
                <span>已读取 {logs.length.toLocaleString()} 字符</span>
              </div>
              <pre className="jq-console">
                {(errorsOnly
                  ? logs
                      .split('\n')
                      .filter((l) => /ERROR|WARNING|Traceback|Exception/i.test(l))
                      .join('\n')
                  : logs) || '暂无日志'}
              </pre>
            </>
          )}{' '}
          {tab === '性能分析' && (
            <div className="jq-console">
              <p>运行阶段耗时</p>
              <p>总耗时：{seconds?.toFixed(3) ?? '—'} 秒</p>
              <p>
                数据准备：{number(prep?.seconds)?.toFixed(3) ?? '—'} 秒{' '}
                {prep ? `（${prep.cache_hit ? '缓存命中' : '首次准备'}）` : ''}
              </p>
              <p>引擎回测：{number(meta.runtime_seconds)?.toFixed(3) ?? '—'} 秒</p>
              <p>当前引擎未输出函数级 profiler 数据，无法展示函数调用耗时。</p>
            </div>
          )}{' '}
          {tab === '策略代码' && (
            <>
              <div className="jq-table-tools">
                <span>
                  回测时的不可变修订 r{data.revision?.revision ?? '—'} · {run.revision_id}
                </span>
                <Button onClick={onRestore}>复制到编辑器</Button>
              </div>
              <Suspense fallback={<div role="status">正在加载策略代码…</div>}>
                <Editor
                  height="520px"
                  language="python"
                  theme="light"
                  value={data.revision?.source ?? ''}
                  options={{
                    readOnly: true,
                    minimap: { enabled: false },
                    automaticLayout: true,
                    editContext: false,
                    scrollBeyondLastLine: false,
                  }}
                />
              </Suspense>
              <p className="jq-note">
                源码 SHA256：{data.revision?.source_hash ?? '—'} · 修改副本后需保存新修订。
              </p>
            </>
          )}{' '}
          {secondary.includes(tab) && (
            <>
              <div className="jq-metric-summary">
                全区间 {tab}：<strong>{value(tab)}</strong>
              </div>
              <p className="jq-note">
                {convention} 按月末展示过去 1 / 3 / 6 / 12
                个日历月的区间统计，不足窗口显示“—”，末月可能未完结。
              </p>
              <Table
                size="small"
                rowKey="month"
                scroll={{ y: 540, x: 'max-content' }}
                dataSource={windows}
                columns={[
                  { title: '日期', dataIndex: 'month' },
                  ...[1, 3, 6, 12].map((w) => ({
                    title: `${w}个月`,
                    dataIndex: String(w),
                    render: (v: number | null) => (v === null ? '—' : v.toFixed(4)),
                  })),
                ]}
                pagination={false}
              />
            </>
          )}
        </section>
      </div>
    </div>
  );
}

export default BacktestDetail;
