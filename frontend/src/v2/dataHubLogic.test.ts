import { describe, expect, test } from 'vitest';
import { defaultDates, params, validate } from './dataHubLogic';
describe('数据中心查询', () => {
  test('默认上一个完整月，包括跨年', () => expect(defaultDates(new Date(2025, 0, 5))).toEqual(['2024-12-01', '2024-12-31']));
  test('分钟仅支持单日', () => expect(validate({symbol:'600519.SH', frequency:'minute', source:'qmt_file', start:'2025-01-01', end:'2025-01-02'})).toContain('单日'));
  test('参数正确编码', () => expect(params({symbol:'600519.SH', needs:'daily,finance'})).toBe('symbol=600519.SH&needs=daily%2Cfinance'));
});
