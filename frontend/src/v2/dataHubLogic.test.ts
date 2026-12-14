import { describe, expect, test } from 'vitest';
import {
  catalogQuery,
  defaultDates,
  inclusiveDays,
  params,
  validate,
  validateRange,
  type Version,
} from './dataHubLogic';
const base = {
  symbol: '600519.SH',
  frequency: 'daily',
  source: 'qmt_file',
  start: '2025-01-01',
  end: '2025-01-31',
};
const version: Version = {
  ...base,
  version: 2,
  count: 3,
  fingerprint: 'abc',
  updated_at: '2025-02-01',
};
describe('数据中心查询', () => {
  test('默认上一个完整月，包括跨年和闰年', () => {
    expect(defaultDates(new Date(2025, 0, 5))).toEqual(['2024-12-01', '2024-12-31']);
    expect(defaultDates(new Date(2024, 2, 1))).toEqual(['2024-02-01', '2024-02-29']);
  });
  test('范围包含起止日，拒绝无效日期和倒序', () => {
    expect(inclusiveDays('2024-02-28', '2024-03-01')).toBe(3);
    expect(validateRange('2025-02-30', '2025-03-01', 31)).toContain('有效');
    expect(validateRange('2025-02-01', '2025-01-01', 31)).toContain('有效');
  });
  test('日线 3660 天及对照 31 天边界', () => {
    expect(validate({ ...base, start: '2020-01-01', end: '2030-01-07' })).toBe('');
    expect(validate({ ...base, start: '2020-01-01', end: '2030-01-08' })).toContain('3660');
    expect(validateRange('2025-01-01', '2025-01-31', 31)).toBe('');
    expect(validateRange('2025-01-01', '2025-02-01', 31)).toContain('31');
  });
  test('分钟仅支持单日且代码必填', () => {
    expect(validate({ ...base, frequency: 'minute', end: '2025-01-02' })).toContain('单日');
    expect(validate({ ...base, symbol: ' ' })).toContain('代码');
  });
  test('目录选择保留标的来源并限制日期', () => {
    const q = catalogQuery({ ...version, start: '2000-01-01', end: '2025-01-31' });
    expect(q.symbol).toBe(base.symbol);
    expect(q.source).toBe(base.source);
    expect(inclusiveDays(q.start, q.end)).toBe(3660);
    const minute = catalogQuery({ ...version, frequency: 'minute' });
    expect(minute.start).toBe(minute.end);
  });
  test('参数正确编码', () =>
    expect(params({ symbol: '600519.SH', needs: 'daily,finance' })).toBe(
      'symbol=600519.SH&needs=daily%2Cfinance',
    ));
});
