import { useState } from 'react';
import { Alert, Select, Space, Typography } from 'antd';
export type Diagnostic = {
  ic?: { date: string; value: number | null; iterations: number }[];
  deciles?: { label: string; return_pct: number }[];
  states?: {
    market: string;
    states: number;
    points: {
      date: string;
      state: number;
      pool_size: number;
      signal: number;
      index_close: number;
    }[];
  }[];
};
export default function HmmDiagnostics({ data }: { data: Diagnostic }) {
  const [market, setMarket] = useState('CSI300'),
    [hover, setHover] = useState<number | null>(null);
  if (data.ic) {
    const points = data.ic.filter((p) => p.value != null) as {
      date: string;
      value: number;
      iterations: number;
    }[];
    if (!points.length) return <Alert message="尚无因子诊断" />;
    const lo = Math.min(0, ...points.map((p) => p.value)),
      hi = Math.max(0, ...points.map((p) => p.value));
    const y = (v: number) => 240 - ((v - lo) / (hi - lo || 1)) * 210;
    const point = points[hover ?? points.length - 1];
    const deciles = data.deciles ?? [],
      min = Math.min(0, ...deciles.map((d) => d.return_pct)),
      max = Math.max(0, ...deciles.map((d) => d.return_pct));
    const x = (v: number) => 120 + ((v - min) / (max - min || 1)) * 650;
    return (
      <>
        <Typography.Title level={5}>因子Rank IC · 调仓日序列</Typography.Title>
        <p>
          {point.date} · IC {point.value.toFixed(5)} · 训练迭代 {point.iterations} 次
        </p>
        <svg
          className="hmm-diagnostic-svg"
          viewBox="0 0 900 285"
          role="img"
          aria-label="全部调仓日因子Rank IC"
          onMouseMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            setHover(
              Math.max(
                0,
                Math.min(
                  points.length - 1,
                  Math.round(
                    ((((e.clientX - r.left) / r.width) * 900 - 60) / 790) * (points.length - 1),
                  ),
                ),
              ),
            );
          }}
        >
          <line x1="60" x2="850" y1={y(0)} y2={y(0)} stroke="#9caeb7" />
          <text x="20" y="25" fontSize="12">
            {hi.toFixed(2)}
          </text>
          <text x="20" y="240" fontSize="12">
            {lo.toFixed(2)}
          </text>
          <path
            d={points
              .map(
                (p, i) => `${i ? 'L' : 'M'}${60 + (i / (points.length - 1)) * 790},${y(p.value)}`,
              )
              .join(' ')}
            fill="none"
            stroke="#176c84"
            strokeWidth="1.5"
          />
          <text x="60" y="275" fontSize="12">
            {points[0].date}
          </text>
          <text x="850" y="275" fontSize="12" textAnchor="end">
            {points[points.length - 1].date}
          </text>
        </svg>
        <Typography.Title level={5}>十档组合累计收益 · 零成本理论账户</Typography.Title>
        <svg
          className="hmm-diagnostic-svg"
          viewBox="0 0 900 350"
          role="img"
          aria-label="十档因子组合累计收益对照"
        >
          {deciles.map((d, i) => (
            <g key={d.label}>
              <text x="8" y={25 + i * 32} fontSize="12">
                {d.label.replace(' · 零成本', '')}
              </text>
              <rect
                x={Math.min(x(0), x(d.return_pct))}
                y={10 + i * 32}
                width={Math.abs(x(d.return_pct) - x(0))}
                height="20"
                fill={d.return_pct >= 0 ? '#176c84' : '#bd635b'}
              />
              <text x={x(d.return_pct) + 8} y={25 + i * 32} fontSize="12">
                {d.return_pct.toFixed(2)}%
              </text>
            </g>
          ))}
        </svg>
      </>
    );
  }
  const series = data.states?.find((s) => s.market === market);
  if (!series) return <Alert message="尚无状态诊断" />;
  const points = series.points,
    p = points[Math.min(hover ?? points.length - 1, points.length - 1)],
    y = (v: number) => 230 - (v / series.states) * 190;
  return (
    <>
      <Space wrap>
        <Typography.Title level={5}>隐状态与动态盈利状态池</Typography.Title>
        <Select
          aria-label="选择状态诊断市场"
          value={market}
          onChange={(v) => {
            setMarket(v);
            setHover(null);
          }}
          options={data.states?.map((s) => ({ value: s.market, label: s.market }))}
        />
      </Space>
      <Alert
        type="info"
        message="状态编号仅表示同一模型内的类别；不同模型的编号不能直接对照。池内状态数量为黑线，彩点为当日识别状态。收盘决策在下一开盘执行。"
      />
      <p>
        {p.date} · 隐状态 {p.state} · 盈利池 {p.pool_size} 个状态 · 次日目标{' '}
        {p.signal ? '持仓' : '空仓'} · 指数收盘 {p.index_close.toFixed(2)}
      </p>
      <svg
        className="hmm-diagnostic-svg"
        viewBox="0 0 900 280"
        role="img"
        aria-label={`${market}隐状态与动态盈利池完整测试区间`}
        onMouseMove={(e) => {
          const r = e.currentTarget.getBoundingClientRect();
          setHover(
            Math.max(
              0,
              Math.min(
                points.length - 1,
                Math.round(
                  ((((e.clientX - r.left) / r.width) * 900 - 60) / 790) * (points.length - 1),
                ),
              ),
            ),
          );
        }}
      >
        {Array.from({ length: series.states + 1 }, (_, i) => (
          <g key={i}>
            <line x1="60" x2="850" y1={y(i)} y2={y(i)} stroke="#e1e8ed" />
            <text data-minor={i % 2 ? 'true' : undefined} x="40" y={y(i) + 4} fontSize="12">
              {i}
            </text>
          </g>
        ))}
        <path
          d={points
            .map(
              (p, i) => `${i ? 'L' : 'M'}${60 + (i / (points.length - 1)) * 790},${y(p.pool_size)}`,
            )
            .join(' ')}
          fill="none"
          stroke="#172d39"
          strokeWidth="1.5"
        />
        {points.map((p, i) => (
          <circle
            key={p.date}
            cx={60 + (i / (points.length - 1)) * 790}
            cy={y(p.state)}
            r="1.7"
            fill={
              [
                '#176c84',
                '#c77728',
                '#7955aa',
                '#b65370',
                '#3e8863',
                '#9c7b35',
                '#4b64a4',
                '#927a93',
                '#6f8236',
              ][p.state]
            }
          />
        ))}
        <text x="60" y="265" fontSize="12">
          {points[0].date}
        </text>
        <text x="850" y="265" fontSize="12" textAnchor="end">
          {points[points.length - 1].date}
        </text>
      </svg>
    </>
  );
}
