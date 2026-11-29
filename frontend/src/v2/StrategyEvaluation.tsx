import { useEffect, useState } from 'react';
import {
  Alert,
  Button,
  Checkbox,
  Descriptions,
  Grid,
  Space,
  Spin,
  Table,
  Tabs,
  Tag,
  Typography,
} from 'antd';
import './strategyEvaluation.css';
type Case = {
  id: string;
  label: string;
  kind: string;
  status: string;
  return_pct?: number;
  annual_pct?: number;
  max_drawdown_pct?: number;
  ending_value?: number;
  delta_return_pp?: number;
  fees?: number;
  commission?: number;
  stamp_tax?: number;
  execution_friction?: number;
  audit?: { status: string };
  first_day_allocations?: { code: string; notional: number; weight_pct: number }[];
  first_day_cash?: number;
};
type Attribution = {
  group?: string;
  code?: string;
  net_profit: number;
  contribution_pp: number;
  profit_share_pct?: number;
  fees: number;
  distributions: number;
  ending_value: number;
};
type Data = {
  status: string;
  completed: number;
  planned: number;
  cases: Case[];
  curves: { id: string; label: string; points: { date: string; value: number }[] }[];
  attribution_groups: Attribution[];
  attribution_etfs: Attribution[];
  attribution_curve: { date: string; stocks: number; etf: number }[];
  limitations?: string[];
  attribution_audit?: { max_error: number; status: string };
  plan?: {
    base_run: string;
    initial_cash: number;
    start: string;
    end: string;
    identity: { source_sha256: string; snapshot_manifest_sha256: string };
  };
};
const endpoint = '/api/v2/strategy-evaluations/small-three-positive';
const download = (name: string) =>
  endpoint + '/artifacts/' + name.split('/').map(encodeURIComponent).join('/');
const money = (v?: number) =>
  v == null
    ? '—'
    : v.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = (v?: number) => (v == null ? '—' : v.toFixed(2) + '%');
const colors = [
  '#2864b2',
  '#d58a13',
  '#278b78',
  '#9e4ba4',
  '#d25344',
  '#608c23',
  '#8b6a4a',
  '#38a1b9',
  '#6b6ab5',
  '#bf7b97',
  '#75828e',
];
function Chart({
  series,
  label,
}: {
  series: { id: string; label: string; points: { date: string; value: number }[] }[];
  label: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const all = series.flatMap((s) => s.points.map((p) => p.value));
  if (!all.length) return <p>场景完成后显示实际曲线。</p>;
  const min = Math.min(0, ...all),
    max = Math.max(1, ...all),
    length = Math.max(...series.map((s) => s.points.length));
  const x = (i: number) => 55 + (i * 900) / Math.max(1, length - 1),
    y = (v: number) => 270 - ((v - min) * 230) / (max - min);
  return (
    <div className="eval-chart">
      <svg
        viewBox="0 0 1020 330"
        role="img"
        aria-label={label}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const b = e.currentTarget.getBoundingClientRect();
          setHover(
            Math.max(
              0,
              Math.min(
                length - 1,
                Math.round(((((e.clientX - b.left) / b.width) * 1020 - 55) / 900) * (length - 1)),
              ),
            ),
          );
        }}
      >
        {Array.from({ length: 6 }, (_, i) => {
          const v = min + ((max - min) * i) / 5;
          return (
            <g key={i}>
              <line x1="55" x2="955" y1={y(v)} y2={y(v)} stroke="#e2e7ee" />
              <text x="962" y={y(v) + 4}>
                {v.toFixed(0)}%
              </text>
            </g>
          );
        })}
        {series.map((s, i) => (
          <polyline
            key={s.id}
            points={s.points.map((p, j) => `${x(j)},${y(p.value)}`).join(' ')}
            stroke={colors[i % colors.length]}
            strokeWidth="2"
            fill="none"
          />
        ))}
        {[0, 0.25, 0.5, 0.75, 1].map((t) => {
          const i = Math.round((length - 1) * t);
          return (
            <text key={t} x={x(i)} y="307" textAnchor="middle">
              {series[0]?.points[i]?.date}
            </text>
          );
        })}
        {hover !== null && (
          <line
            x1={x(hover)}
            x2={x(hover)}
            y1="35"
            y2="275"
            stroke="#75869b"
            strokeDasharray="4 4"
          />
        )}
      </svg>
      <Space wrap>
        {series.map((s, i) => (
          <span key={s.id} style={{ color: colors[i % colors.length] }}>
            ■ {s.label}
            {hover !== null && s.points[hover]
              ? ` ${s.points[hover].date}：${s.points[hover].value.toFixed(2)}%`
              : ''}
          </span>
        ))}
      </Space>
    </div>
  );
}
export default function StrategyEvaluation() {
  const screens = Grid.useBreakpoint();
  const [data, setData] = useState<Data | null>(null),
    [error, setError] = useState(''),
    [chosen, setChosen] = useState<string[]>([
      'baseline',
      'etf_equal_hold',
      'etf_original_funding',
    ]);
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    async function load() {
      try {
        const r = await fetch(endpoint, { signal: controller.signal });
        if (!r.ok) throw Error('读取策略评估失败：' + r.status);
        const value = await r.json();
        if (!cancelled) {
          setData(value);
          setError('');
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      }
    }
    void load();
    const timer = setInterval(load, 10000);
    return () => {
      cancelled = true;
      controller.abort();
      clearInterval(timer);
    };
  }, []);
  if (error) return <Alert type="error" message={error} />;
  if (!data) return <Spin />;
  const complete = data.status === 'COMPLETED',
    baseline = data.cases.find((c) => c.id === 'baseline');
  const columns = [
    {
      title: '场景',
      dataIndex: 'label',
      fixed: screens.md ? ('left' as const) : undefined,
      width: screens.md ? 240 : 170,
    },
    { title: '期末资产（元）', dataIndex: 'ending_value', render: money },
    { title: '累计收益', dataIndex: 'return_pct', render: pct },
    { title: '年化（250日）', dataIndex: 'annual_pct', render: pct },
    { title: '最大收盘回撤', dataIndex: 'max_drawdown_pct', render: pct },
    {
      title: '相对原策略（百分点）',
      dataIndex: 'delta_return_pp',
      render: (v?: number) => (v == null ? '—' : `${v >= 0 ? '+' : ''}${v.toFixed(2)}`),
    },
    { title: '交易成本（元）', dataIndex: 'fees', render: money },
    {
      title: '状态',
      render: (_: unknown, c: Case) => (
        <Tag color={c.status === 'SUCCEEDED' ? 'green' : c.status === 'FAILED' ? 'red' : 'blue'}>
          {c.status === 'SUCCEEDED'
            ? '已完成'
            : c.status === 'RUNNING'
              ? '运行中'
              : c.status === 'FAILED'
                ? '失败'
                : '排队中'}
        </Tag>
      ),
    },
    {
      title: '明细',
      render: (_: unknown, c: Case) =>
        complete ? (
          <Space>
            <a href={download(`derived/${c.id}_trades.csv`)}>成交费用</a>
            <a href={download(`cases/${c.id}/daily_records.csv`)}>每日资产</a>
          </Space>
        ) : (
          '—'
        ),
    },
  ];
  const attrColumns = [
    { title: '部分', render: (_: unknown, r: Attribution) => r.code ?? r.group },
    { title: '净贡献（元）', dataIndex: 'net_profit', render: money },
    { title: '贡献（百分点）', dataIndex: 'contribution_pp', render: (v: number) => v.toFixed(2) },
    { title: '占总净利润', dataIndex: 'profit_share_pct', render: pct },
    { title: '费用（元）', dataIndex: 'fees', render: money },
    { title: '分红入账（元）', dataIndex: 'distributions', render: money },
    { title: '期末市值（元）', dataIndex: 'ending_value', render: money },
  ];
  const controls = data.cases.filter((c) => c.kind !== 'stress'),
    pressures = data.cases.filter((c) => c.kind === 'stress');
  return (
    <section className="evaluation-page" aria-label="小盘三正策略评估">
      <div className="eval-heading">
        <div>
          <Typography.Text type="secondary">策略评估 · 固定参数 / 冻结数据</Typography.Text>
          <h1>小盘三正：收益归因与执行压力</h1>
          <p>2019—2025年 · 初始10万元 · 沪深A股及原三只ETF · 排除北交所</p>
        </div>
        <Tag color={complete ? 'green' : 'blue'}>
          {complete ? '全部完成' : `${data.completed}/${data.planned} 场景完成`}
        </Tag>
      </div>
      <Alert
        type="warning"
        showIcon
        message="日线开盘近似，非真实9:35成交；本研究不接实盘"
        description="财务使用QMT保存版本，缺失按原规则排除。价格滑点受保护价限制，日级延迟不能代表分钟成交偏差。所有档位计算前固定，未搜索最优参数。"
      />
      <Space wrap className="eval-downloads">
        <Button href={'/?run=' + data.plan?.base_run}>原策略回测</Button>
        {complete && (
          <>
            <Button href={download('evaluation.zip')}>下载完整研究包</Button>
            <Button href={`/api/v2/runs/${data.plan?.base_run}/artifacts/frozen_data.zip`}>
              冻结输入ZIP
            </Button>
            <Button href={download('REPORT.md')}>研究报告</Button>
            <Button href={download('case_summary.csv')}>场景汇总CSV</Button>
            <Button href={download('attribution_assets.csv')}>逐证券归因</Button>
            <Button href={download('annual_comparison.csv')}>年度对比</Button>
            <Button href={download('plan.json')}>冻结计划</Button>
          </>
        )}
      </Space>
      {baseline?.return_pct !== undefined && (
        <div className="eval-cards">
          {[
            ['原策略累计收益', pct(baseline.return_pct)],
            ['原策略年化', pct(baseline.annual_pct)],
            ['原策略最大回撤', pct(baseline.max_drawdown_pct)],
            ['原策略期末资产', money(baseline.ending_value)],
          ].map(([label, value]) => (
            <div key={label}>
              <span>{label}</span>
              <strong>{value}</strong>
            </div>
          ))}
        </div>
      )}
      <Tabs
        items={[
          {
            key: 'comparison',
            label: 'ETF组合对照',
            children: (
              <>
                <p>
                  对照一初始各1/3预算买入持有，分红留现金；对照二取消股票、保留原ETF每日1%预算与5倍现金门槛。整手和费用会造成残余现金，不能假定实际权重恰好等权。下方明细列出ETF买入金额占初始资金的比例和现金；原策略另有股票持仓。
                </p>
                <Table
                  rowKey="id"
                  dataSource={controls}
                  columns={columns}
                  pagination={false}
                  scroll={{ x: 'max-content' }}
                />
                {controls
                  .filter((c) => c.first_day_allocations)
                  .map((c) => (
                    <details key={c.id}>
                      <summary>{c.label}：首日买入资金占比及现金</summary>
                      <p>
                        {c.first_day_allocations
                          ?.map((a) => `${a.code} ${a.weight_pct.toFixed(2)}%`)
                          .join('；')}
                        ；首日收盘现金 {money(c.first_day_cash)} 元。
                      </p>
                    </details>
                  ))}
                <p>差额同时包含选股、资金使用和资产配置变化，不能全部视为选股Alpha。</p>
              </>
            ),
          },
          {
            key: 'attribution',
            label: '股票 / ETF净利润归因',
            children: (
              <>
                <p>
                  净贡献＝期末市值＋累计卖出－累计买入－费用＋现金分红，包含浮盈。贡献百分点以初始10万元为分母，不能当作独立分仓收益率。
                </p>
                <Table
                  rowKey="group"
                  dataSource={data.attribution_groups ?? []}
                  columns={attrColumns}
                  pagination={false}
                  scroll={{ x: 'max-content' }}
                />
                <h3>三只ETF明细</h3>
                <Table
                  rowKey="code"
                  dataSource={data.attribution_etfs ?? []}
                  columns={attrColumns}
                  pagination={false}
                  scroll={{ x: 'max-content' }}
                />
                <Chart
                  label="股票和ETF累计贡献"
                  series={[
                    {
                      id: 'stocks',
                      label: '股票贡献',
                      points: (data.attribution_curve ?? []).map((p) => ({
                        date: p.date,
                        value: p.stocks,
                      })),
                    },
                    {
                      id: 'etf',
                      label: 'ETF贡献',
                      points: (data.attribution_curve ?? []).map((p) => ({
                        date: p.date,
                        value: p.etf,
                      })),
                    },
                  ]}
                />
                {data.attribution_audit && (
                  <p>
                    逐日归因勾稽：{data.attribution_audit.status}，最大差额{' '}
                    {data.attribution_audit.max_error.toExponential(2)} 元。
                  </p>
                )}
              </>
            ),
          },
          {
            key: 'stress',
            label: '费用 / 滑点 / 延迟压力',
            children: (
              <>
                <p>
                  佣金倍数包含每笔最低佣金，基础印花税不变。价格滑点在原单边12.3bp上增加10/20bp，仍受原保护价裁剪。全资产额外20bp成本另行扣款，覆盖保护价可能掩盖的经济摩擦。
                </p>
                <p>
                  压力测试针对完整原策略，ETF对照使用基线成本；不能据此断言同压力下相对ETF的输赢。延迟场景先冻结候选与预算，1/2个官方交易日后按执行日开盘近似、当时持仓与现金校验。最后未到期决策不执行；不是分钟报价或跨日挂单。
                </p>
                <Table
                  rowKey="id"
                  dataSource={pressures}
                  columns={columns}
                  pagination={false}
                  scroll={{ x: 'max-content' }}
                />
              </>
            ),
          },
          {
            key: 'evidence',
            label: '数据与验证',
            children: (
              <>
                <Descriptions
                  bordered
                  column={1}
                  items={[
                    {
                      key: 'source',
                      label: '原源码SHA256',
                      children: <code>{data.plan?.identity.source_sha256}</code>,
                    },
                    {
                      key: 'data',
                      label: '冻结输入清单SHA256',
                      children: <code>{data.plan?.identity.snapshot_manifest_sha256}</code>,
                    },
                    {
                      key: 'scope',
                      label: '交易范围',
                      children: '仅沪深A股与511220/518880/513500；北交所排除；未接实盘',
                    },
                  ]}
                />
                {data.limitations?.map((s, i) => (
                  <p key={i}>{s}</p>
                ))}
                <p>
                  各场景独立核验现金、股数、收盘价、净值和延迟因果顺序。计算完成不等于取得实盘资格。
                </p>
              </>
            ),
          },
        ]}
      />
      <div className="eval-chart-panel">
        <h3>累计收益对比</h3>
        <Checkbox.Group
          value={chosen}
          onChange={(v) => setChosen(v as string[])}
          options={(data.curves ?? []).map((c) => ({ value: c.id, label: c.label }))}
        />
        <Chart
          label="原策略、ETF组合与压力场景收益曲线"
          series={(data.curves ?? []).filter((c) => chosen.includes(c.id))}
        />
      </div>
    </section>
  );
}
