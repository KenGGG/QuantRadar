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
