import { useEffect, useState } from 'react';
import { Alert, Button, Modal, Select, Space, Table, Tag, Typography } from 'antd';

type Account = {
  symbol: string;
  cooldown: number;
  cost_multiplier: number;
  annual_return: number;
  max_drawdown: number;
  closed_trades: number;
  win_rate: number | null;
  capital_utilization: number;
};
type Curve = { symbol: string; cooldown: number; points: { date: string; total_value: number }[] };
type Trade = {
  symbol: string;
  cooldown: number;
  entry_date: string;
  exit_date: string;
  reason: string;
  holding_sessions: number;
  net_profit: number;
  net_return: number;
};
type Stage = {
  stage: number;
  acceptance?: { accepted: boolean } | null;
  accounts: (Account & { label?: string; config_key?: string; period: string })[];
  trace?: unknown;
  contract?: unknown;
  review?: unknown;
  freeze?: unknown;
  rolling?: unknown;
  cross_fund?: unknown;
  report?: string;
};
type Detail = {
  daily: { date: string; total_value: number }[];
  fills: { date: string; time: string; quantity: number; price: number; fee: number }[];
};
type View = {
  missing_evidence?: string[];
  status: string;
  accepted: boolean;
  accounts: Account[];
  curves: Curve[];
  stages?: Stage[];
  trades?: Trade[];
  first_divergences?: {
    symbol: string;
    first_nav_divergence: string | null;
    nav0: number | null;
    nav60: number | null;
  }[];
  report?: string;
  model_feedback?: string;
  acceptance?: { pending: string[] };
};
const percent = (v: number | null) => (v == null ? '—' : `${(v * 100).toFixed(2)}%`);

export default function EtfVolumeResearch() {
  const [view, setView] = useState<View | null>(null),
    [error, setError] = useState(''),
    [symbol, setSymbol] = useState('510500.XSHG');
  const [detail, setDetail] = useState<Detail | null>(null),
    [detailTitle, setDetailTitle] = useState('');
  async function openAccount(stage: number, row: Stage['accounts'][number]) {
    try {
      const q = new URLSearchParams({
        stage: String(stage),
        identity: row.label ?? row.config_key ?? '',
        period: row.period,
        cost: String(row.cost_multiplier),
        symbol: row.symbol,
      });
      const r = await fetch('/api/v2/etf-volume-research/account?' + q);
      if (!r.ok) throw Error(`账户详情 ${r.status}`);
      setDetail(await r.json());
      setDetailTitle(
        `${row.symbol} · ${row.label ?? row.config_key} · ${row.period} · 成本${row.cost_multiplier}`,
      );
    } catch (e) {
      setError(String(e));
    }
  }
  async function refresh() {
    try {
      const r = await fetch('/api/v2/etf-volume-research');
      if (!r.ok) throw Error(`研究接口 ${r.status}`);
      setView(await r.json());
      setError('');
    } catch (e) {
      setError(String(e));
    }
  }
  useEffect(() => {
    void refresh();
  }, []);
  const curves = view?.curves.filter((c) => c.symbol === symbol) ?? [];
  const all = curves.flatMap((c) => c.points.map((p) => p.total_value));
  const low = Math.min(500000, ...all),
    high = Math.max(500001, ...all);
  const colors = ['#1677ff', '#52a03b', '#a45ada', '#d78a14', '#d43868', '#188c8c'];
  return (
    <section style={{ maxWidth: 1400, margin: 'auto' }}>
      <Modal
        title={detailTitle}
        open={!!detail}
        onCancel={() => setDetail(null)}
        footer={null}
        width={1050}
      >
        <p>每日账户净值；买卖均为本地诊断成交，不代表正式交易资格。</p>
        {detail &&
          (() => {
            const values = detail.daily.map((d) => d.total_value),
              lo = Math.min(...values),
              hi = Math.max(lo + 1, ...values);
            return (
              <svg
                role="img"
                aria-label="所选账户净值"
                viewBox="0 0 1000 250"
                style={{ width: '100%', background: '#f7f9fc' }}
              >
                <polyline
                  fill="none"
                  stroke="#1677ff"
                  strokeWidth="2"
                  points={detail.daily
                    .map(
                      (d, i) =>
                        `${10 + (i / Math.max(1, values.length - 1)) * 980},${240 - ((d.total_value - lo) / (hi - lo)) * 230}`,
                    )
                    .join(' ')}
                />
              </svg>
            );
          })()}
        <Table
          rowKey={(_, i) => String(i)}
          size="small"
          pagination={{ pageSize: 10 }}
          scroll={{ x: 650 }}
          dataSource={detail?.fills ?? []}
          columns={[
            { title: '日期', dataIndex: 'date' },
            { title: '时点', dataIndex: 'time' },
            { title: '成交份额（负数卖出）', dataIndex: 'quantity' },
            { title: '成交价', dataIndex: 'price' },
            { title: '费用', dataIndex: 'fee' },
          ]}
        />
      </Modal>
      <Space wrap>
        <Typography.Title level={3}>ETF放量策略 · 三轮研究</Typography.Title>
        <Button onClick={() => void refresh()}>刷新结果</Button>
        <Button
          disabled={!view}
          href="/api/v2/etf-volume-research/export"
          download="etf-volume-research.json"
        >
          导出当前证据
        </Button>
      </Space>
      {error && <Alert type="error" message={error} />}
      {!!view?.missing_evidence?.length && <Alert type="warning" message="当前工作区缺少专题证据"
        description={view.missing_evidence.join('、')} />}
      <Alert
        showIcon
        type={view?.accepted ? 'success' : 'warning'}
        message={view?.accepted ? '第一轮已验收' : '第一轮尚未验收'}
        description="研究顺序：冷却机制 → 买入规则 → 退出规则。当前为有条件诊断账户；七账户均值不等于跨ETF组合。"
      />
      <p>
        <Tag>阶段1：冷却对照</Tag>
        {[2, 3].map((n) => (
          <Tag key={n}>
            阶段{n}：
            {view?.stages?.find((s) => s.stage === n)?.acceptance?.accepted
              ? '研究验收通过'
              : '研究/验收进行中'}
          </Tag>
        ))}
        第一轮模型反馈：{view?.model_feedback === 'available' ? '已保存' : '尚未取得'}
        ；后续研究员：当前对话
      </p>
      {view?.acceptance?.pending?.length ? (
        <Alert
          type="info"
          message="待完成验收项"
          description={view.acceptance.pending.join('；')}
        />
      ) : null}
      <Table<Account>
        rowKey={(r) => `${r.symbol}-${r.cooldown}-${r.cost_multiplier}`}
        dataSource={view?.accounts ?? []}
        size="small"
        scroll={{ x: 900 }}
        pagination={{ pageSize: 14 }}
        columns={[
          { title: 'ETF', dataIndex: 'symbol' },
          { title: '冷却记录', dataIndex: 'cooldown' },
          { title: '成本倍数', dataIndex: 'cost_multiplier' },
          { title: '净年化', dataIndex: 'annual_return', render: percent },
          { title: '最大回撤', dataIndex: 'max_drawdown', render: percent },
          { title: '平仓数', dataIndex: 'closed_trades' },
          { title: '胜率', dataIndex: 'win_rate', render: percent },
          { title: '资金利用率', dataIndex: 'capital_utilization', render: percent },
        ]}
      />
      <Space wrap>
        <Typography.Title level={4}>连续账户净值 · 原成本</Typography.Title>
        <Select
          value={symbol}
          onChange={setSymbol}
          options={[...new Set(view?.accounts.map((a) => a.symbol) ?? [])].map((value) => ({
            value,
            label: value,
          }))}
        />
      </Space>
      <p>
        纵轴范围：{low.toFixed(0)}—{high.toFixed(0)}
        元；横轴按原始交易记录顺序。开发期与后段历史均已被查看，不是未见测试。
      </p>
      <svg
        role="img"
        aria-label={`${symbol}六组冷却账户净值`}
        viewBox="0 0 1000 300"
        style={{ width: '100%', background: '#f7f9fc', border: '1px solid #ddd' }}
      >
        {curves.map((c, i) => (
          <polyline
            key={c.cooldown}
            fill="none"
            stroke={colors[i % colors.length]}
            strokeWidth="1.5"
            points={c.points
              .map(
                (p, j) =>
                  `${10 + (j / Math.max(1, c.points.length - 1)) * 980},${290 - ((p.total_value - low) / (high - low)) * 280}`,
              )
              .join(' ')}
          />
        ))}
      </svg>
      <Space wrap>
        {curves.map((c, i) => (
          <Tag key={c.cooldown} color={colors[i % colors.length]}>
            {c.cooldown}根
          </Tag>
        ))}
      </Space>
      <Typography.Title level={4}>0根与60根首次净值分歧</Typography.Title>
      <Table
        rowKey="symbol"
        size="small"
        pagination={false}
        dataSource={view?.first_divergences?.filter((d) => d.symbol === symbol) ?? []}
        columns={[
          { title: 'ETF', dataIndex: 'symbol' },
          { title: '首处分歧日期', dataIndex: 'first_nav_divergence' },
          { title: '0根净值', dataIndex: 'nav0', render: (v) => (v == null ? '—' : v.toFixed(2)) },
          {
            title: '60根净值',
            dataIndex: 'nav60',
            render: (v) => (v == null ? '—' : v.toFixed(2)),
          },
        ]}
      />
      <Typography.Title level={4}>逐笔已平仓交易 · 原成本</Typography.Title>
      <p>
        净损益包含费用及持有期间应计分红；期末未平仓不计入下表。不同账户的金额差异包含资金路径影响。
      </p>
      <Table<Trade>
        rowKey={(r) => `${r.cooldown}-${r.entry_date}-${r.exit_date}`}
        dataSource={view?.trades?.filter((t) => t.symbol === symbol) ?? []}
        size="small"
        scroll={{ x: 850 }}
        pagination={{ pageSize: 12 }}
        columns={[
          { title: '冷却', dataIndex: 'cooldown' },
          { title: '买入日期', dataIndex: 'entry_date' },
          { title: '卖出日期', dataIndex: 'exit_date' },
          { title: '退出原因', dataIndex: 'reason' },
          { title: '持有交易日', dataIndex: 'holding_sessions' },
          { title: '净损益', dataIndex: 'net_profit', render: (v) => v.toFixed(2) },
          { title: '净收益率', dataIndex: 'net_return', render: percent },
        ]}
      />
      <details>
        <summary>研究报告与局限</summary>
        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
          {view?.report ?? '尚无报告'}
        </pre>
      </details>
      {view?.stages?.map((stage) => (
        <section key={stage.stage}>
          <Typography.Title level={3}>
            第{stage.stage}轮 · {stage.stage === 2 ? '买入规则' : '退出规则'}
          </Typography.Title>
          <Alert
            type="info"
            message="试验完成不等于优化成功"
            description="保留原基准与失败候选；以下是独立账户指标，后段历史已被查看。"
          />
          <details>
            <summary>假设、参数范围与选择轨迹</summary>
            <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
              {JSON.stringify(
                {
                  contract: stage.contract,
                  trace: stage.trace,
                  review: stage.review,
                  freeze: stage.freeze,
                },
                null,
                2,
              )}
            </pre>
          </details>
          <Table
            rowKey={(_, i) => String(i)}
            size="small"
            dataSource={stage.accounts}
            scroll={{ x: 950 }}
            pagination={{ pageSize: 14 }}
            columns={[
              { title: '版本', render: (_, r) => r.label ?? r.config_key },
              { title: '区间', dataIndex: 'period' },
              { title: 'ETF', dataIndex: 'symbol' },
              { title: '成本倍数', dataIndex: 'cost_multiplier' },
              { title: '净年化', dataIndex: 'annual_return', render: percent },
              { title: '最大回撤', dataIndex: 'max_drawdown', render: percent },
              { title: '平仓数', dataIndex: 'closed_trades' },
              { title: '胜率', dataIndex: 'win_rate', render: percent },
              { title: '资金利用率', dataIndex: 'capital_utilization', render: percent },
              {
                title: '证据',
                render: (_, r) => (
                  <Button onClick={() => void openAccount(stage.stage, r)}>曲线与成交</Button>
                ),
              },
            ]}
          />
          <details>
            <summary>时间顺序与跨ETF检查</summary>
            <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
              {JSON.stringify({ rolling: stage.rolling, cross_fund: stage.cross_fund }, null, 2)}
            </pre>
          </details>
          <details>
            <summary>本轮报告</summary>
            <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
              {stage.report ?? '尚无报告'}
            </pre>
          </details>
        </section>
      ))}
    </section>
  );
}
