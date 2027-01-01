import { useEffect, useState } from 'react';
import { Alert, Button, Card, Radio, Space, Spin, Table, Tag, Typography } from 'antd';

type Trial = {
  key: string;
  group: string;
  parameters: Record<string, unknown>;
  revision: string;
  source_sha256: string;
  run_id: string;
  start: string;
  end: string;
  first_trade: string;
  warmup_bars: number;
  earliest: string | null;
  costs: { commission_rate: number; minimum_cny: number; fixed_slippage_cny_per_share: number };
  days: number;
  trades: number;
  annual_pct: number;
  return_pct: number;
  drawdown_pct: number;
  annual_delta_pp: number | null;
  sharpe: number;
  fees: number;
  yearly_pct: Record<string, number>;
};
type Evidence = { rows: Trial[]; convention: string };
const names: Record<string, string> = {
  original_full: '原版',
  original: '原版',
  original_start_2022: '从 2022 年开始',
  equal_monthly: '四只等权月调',
  momentum_25: '简单 25 日动量',
  bias_48: '均线 48 日',
  bias_72: '均线 72 日',
  momentum_20: '动量 20 日',
  momentum_30: '动量 30 日',
  'switch_1.2': '切换倍率 1.2',
  'switch_1.8': '切换倍率 1.8',
  weights_equal: '因子等权',
  weights_efficiency_60: '效率权重 60%',
  cost_2x: '成本 2 倍',
  cost_3x: '成本 3 倍',
};
const groups = [
  { value: 'cost', label: '成本压力' },
  { value: 'sensitivity', label: '参数敏感性' },
  { value: 'control', label: '同池基准' },
  { value: 'review', label: '后段回顾' },
  { value: 'start', label: '起点变化' },
];
const note: Record<string, string> = {
  cost: '佣金、最低佣金和固定价格滑点同时放大。滑点按价格单位计算，未模拟订单簿深度。',
  sensitivity: '窗口长度会影响预热和首笔成交日。这里比较整套规则，不能把收益差全部归于单个因子。',
  control: '每个账户使用同一交易区间。简单动量对照同时改变了切换门槛，不能单独衡量一个因子的贡献。',
  review: '后段成绩已经查看。该区间只用于历史复核，不能作为新的盲测样本。',
  start: '起点不同会改变预热和持仓路径。两个账户的观察区间不同，不计算年化差。',
};
function name(key: string) {
  const id = key.replace(/^followup_/, '');
  return names[id] ?? id.replace(/^hold_/, '持有 ');
}
const pct = (x: number) => x.toFixed(2) + '%';
const endpoint = '/api/v2/validation/etf';

export default function ValidationEtf() {
  const [data, setData] = useState<Evidence>();
  const [error, setError] = useState('');
  const [group, setGroup] = useState('cost');
  useEffect(() => {
    const controller = new AbortController();
    fetch(endpoint, { signal: controller.signal })
      .then(async (r) => {
        const body = await r.json();
        if (!r.ok) throw Error(body.detail || '档案读取失败');
        if (!controller.signal.aborted) setData(body);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, []);
  if (error) return <Alert message={error} type="error" showIcon />;
  if (!data) return <Spin className="validation-loading" />;
  const rows = data.rows.filter(
    (r) => r.group === group || (group !== 'review' && r.group === 'original'),
  );
  const scale = Math.max(1, ...rows.map((r) => Math.abs(r.annual_pct)));
  return (
    <Card className="etf-validation">
      <div className="etf-validation-head">
        <div>
          <Typography.Title level={4}>ETF 三因子轮动对照</Typography.Title>
          <Space wrap>
            <Tag color="blue">{data.rows.length} 组预设实验</Tag>
            <span>已归档 · 历史回顾</span>
          </Space>
        </div>
        <Button href={endpoint} download="ETF三因子对照.json">
          导出全部实验
        </Button>
      </div>
      <Radio.Group
        options={groups}
        optionType="button"
        buttonStyle="solid"
        value={group}
        onChange={(e) => setGroup(e.target.value)}
        aria-label="三因子对照组"
      />
      <p>{note[group]}</p>
      <div className="etf-validation-bars" aria-label="年化收益比较">
        {rows.map((row) => (
          <div key={row.key}>
            <span>{name(row.key)}</span>
            <span className="etf-validation-track">
              <span
                style={{
                  width: (Math.abs(row.annual_pct) / scale) * 100 + '%',
                  background:
                    row.annual_pct < 0 ? '#af4d31' : row === rows[0] ? '#245b9e' : '#39857e',
                }}
              />
            </span>
            <strong>{pct(row.annual_pct)}</strong>
          </div>
        ))}
      </div>
      <Table<Trial>
        key={group}
        size="small"
        rowKey="key"
        dataSource={rows}
        pagination={false}
        scroll={{ x: 940 }}
        expandable={{
          expandedRowRender: (row) => (
            <div className="etf-validation-detail">
              <Space wrap>
                {Object.entries(row.yearly_pct).map(([y, v]) => (
                  <Tag key={y}>
                    {y} 年 {pct(v)}
                  </Tag>
                ))}
              </Space>
              <div>
                预热 {row.warmup_bars} 根　{row.earliest && `最早允许交易 ${row.earliest}　`}
                首笔成交 {row.first_trade}　共 {row.days} 个交易日　记录费用 {row.fees.toFixed(2)}{' '}
                元
              </div>
              <div>
                单边佣金 {(row.costs.commission_rate * 100).toFixed(2)}%　最低{' '}
                {row.costs.minimum_cny} 元／笔　 固定滑点参数{' '}
                {row.costs.fixed_slippage_cny_per_share.toFixed(3)} 元／份
              </div>
              <div>
                参数 <code>{JSON.stringify(row.parameters)}</code>
              </div>
              <div>
                运行 <code>{row.run_id}</code>　策略修订 <code>{row.revision}</code>
              </div>
              <div>
                源码 SHA-256 <code>{row.source_sha256}</code>
              </div>
            </div>
          ),
        }}
        columns={[
          { title: '情景', dataIndex: 'key', render: name },
          { title: '评估区间', render: (_, r) => r.start + ' 至 ' + r.end },
          { title: '年化', dataIndex: 'annual_pct', align: 'right', render: pct },
          {
            title: '较同期原版（百分点）',
            dataIndex: 'annual_delta_pp',
            align: 'right',
            render: (v: number | null) => (v === null ? '—' : (v > 0 ? '+' : '') + v.toFixed(2)),
          },
          { title: '累计', dataIndex: 'return_pct', align: 'right', render: pct },
          { title: '最大回撤', dataIndex: 'drawdown_pct', align: 'right', render: pct },
          {
            title: '夏普',
            dataIndex: 'sharpe',
            align: 'right',
            render: (v: number) => v.toFixed(3),
          },
          { title: '成交笔数', dataIndex: 'trades', align: 'right' },
        ]}
      />
      <p>{data.convention} 展开每行可核对年度表现、运行及策略版本。</p>
    </Card>
  );
}
