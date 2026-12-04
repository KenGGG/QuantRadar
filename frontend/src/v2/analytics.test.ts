import { expect, test } from 'vitest';
import { statistics, rolling } from './analytics';

test('empty or invalid daily returns yield no metrics', () => {
  expect(statistics([])).toEqual({});
  expect(statistics([{ date: '2024-01-01', p: -2, b: null }])).toEqual({});
});

test('cumulative return compounds and missing benchmark stays unavailable', () => {
  const points = [
    { date: '2024-01-01', p: 0.1, b: null },
    { date: '2024-01-02', p: -0.1, b: null },
  ];
  expect(statistics(points)['策略收益']).toBeCloseTo(-1);
  expect(statistics(points)['基准收益']).toBeUndefined();
  expect(rolling(points, '策略收益')[0]['3']).toBeNull();
});

const sample = [
  { date: '2024-01-01', p: 0.02, b: 0.01 },
  { date: '2024-02-01', p: -0.01, b: -0.005 },
  { date: '2024-03-01', p: -0.02, b: -0.01 },
];
test('CAPM, Sharpe, Sortino and information ratio follow the published dashboard convention', () => {
  const r = statistics(sample);
  const annual = (1.02 * 0.99 * 0.98) ** (250 / 3) - 1;
  const benchmark = (1.01 * 0.995 * 0.99) ** (250 / 3) - 1;
  const volatility = Math.sqrt(250 * 0.0004333333333333333);
  expect(r['贝塔']).toBeCloseTo(2);
  expect(r['阿尔法']).toBeCloseTo(annual - (0.04 + 2 * (benchmark - 0.04)));
  expect(r['夏普比率']).toBeCloseTo((annual - 0.04) / volatility);
  expect(r['索提诺比率']).toBeCloseTo((annual - 0.04) / Math.sqrt(250 * 0.00005));
  expect(r['信息比率']).toBeCloseTo((annual - benchmark) / (volatility / 2));
});
test('drawdown measures the compounded decline from peak to trough', () => {
  const r = statistics(sample);
  expect(r['最大回撤']).toBeCloseTo(2.98);
  expect(r['最大回撤区间']).toBe('2024-01-01 至 2024-03-01');
});
test('closed sells determine win rate and gross profit to loss ratio', () => {
  const trades = [
    ['买入', '99'],
    ['卖出', '6'],
    ['卖出', '-2'],
  ].map(([side, pnl]) => ({ 方向: side, realized_pnl_gross: pnl }));
  const r = statistics(sample, trades);
  expect(r['胜率']).toBe(0.5);
  expect(r['盈亏比']).toBe(3);
});
test('rolling windows require consecutive distinct calendar months', () => {
  expect(rolling(sample, '策略收益')[2]['3']).toBeCloseTo(1.02 * 0.99 * 0.98 - 1);
  expect(
    rolling([...sample.slice(0, 2), { ...sample[2], date: '2024-04-01' }], '策略收益')[2]['3'],
  ).toBeNull();
});
test('flat benchmark leaves beta and alpha undefined', () => {
  const r = statistics(sample.map((p) => ({ ...p, b: 0 })));
  expect(r['贝塔']).toBeNull();
  expect(r['阿尔法']).toBeNull();
});
