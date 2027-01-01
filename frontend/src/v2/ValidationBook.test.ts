import { describe, expect, it } from 'vitest';
import { bookInputs, chartPoints, equalAllocations } from './ValidationBookLogic';

describe('组合研究输入', () => {
  const inputs = [
    { id: 'fixed-etf:rotation', percent: 42 },
    { id: 'fixed-etf:bond', percent: 28 },
  ];

  it('保留用户指定的现金比例和费用单位', () => {
    expect(bookInputs(inputs, 250000, 'weekly', 15)).toEqual({
      allocations: [
        { source_id: 'fixed-etf:rotation', weight: 0.42 },
        { source_id: 'fixed-etf:bond', weight: 0.28 },
      ],
      initial_cash: 250000,
      frequency: 'weekly',
      transfer_fee_bps: 15,
    });
  });

  it('支持平均分配小数余量', () => {
    const equal = equalAllocations(['a', 'b', 'c']);
    expect(equal.map((row) => row.percent)).toEqual([33.34, 33.33, 33.33]);
    expect(bookInputs(equal, 1000, 'none', 0).allocations).toHaveLength(3);
  });

  it('阻止权重超额、缺失和无效资金', () => {
    expect(() => bookInputs([...inputs, { id: 'c', percent: 31 }], 100, 'monthly', 1)).toThrow(
      /不能超过/,
    );
    expect(() => bookInputs([...inputs, { id: 'c', percent: null }], 100, 'monthly', 1)).toThrow(
      /大于 0%/,
    );
    expect(() => bookInputs(inputs, Infinity, 'monthly', 1)).toThrow(/初始资金/);
    expect(() => bookInputs(inputs, 100, 'monthly', 10000)).toThrow(/费率/);
  });
});

describe('组合观测图', () => {
  it('保留不规则日期的距离', () => {
    const chart = chartPoints([
      { date: '2026-01-01', value: 0 },
      { date: '2026-01-02', value: -0.1 },
      { date: '2026-01-11', value: 0.1 },
    ]);
    expect(chart.points).toBe('2.00,60.00 41.60,108.00 398.00,12.00');
    expect(chart.zero).toBe(60);
  });

  it('全现金相同净值仍生成有限坐标', () => {
    const chart = chartPoints([
      { date: '2026-01-01', value: 0 },
      { date: '2026-01-02', value: 0 },
    ]);
    expect(chart.points).toBe('2.00,12.00 398.00,12.00');
  });
});
