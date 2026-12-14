import { afterEach, describe, expect, test, vi } from 'vitest';
import {
  beijingTime,
  catalogQuery,
  defaultDates,
  inclusiveDays,
  params,
  syncReference,
  tableFields,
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
afterEach(() => vi.unstubAllGlobals());
describe('数据中心查询', () => {
  test('原始与入库行情日期在前，分钟时间包含日期时去掉重复列', () => {
    const date = '2026-12-03';
    const expected = ['date', 'open', 'close', 'amount'];
    expect(tableFields([{ amount: 1, close: 2, date, open: 2 }])).toEqual(expected);
    expect(tableFields([{ open: 2, close: 2, amount: 1, date }])).toEqual(expected);
    expect(tableFields([{ close: 2, date, time: date + ' 09:31:00' }])).toEqual(['time', 'close']);
    expect(tableFields([{ close: 2, date, time: '09:31' }])).toEqual(['time', 'date', 'close']);
    expect(tableFields([{ label: '项目', value: 4 }])).toEqual(['label', 'value']);
  });
  test('更新时间按北京时间显示，不猜测缺失的时区', () => {
    expect(beijingTime('2026-12-14T11:59:48.378504+00:00')).toBe('2026-12-14 19:59（北京时间）');
    expect(beijingTime('2026-12-14T20:00:00Z')).toBe('2026-12-15 04:00（北京时间）');
    expect(beijingTime('2026-12-14T11:59:48')).toBe('时间未标注时区');
    expect(beijingTime('无效Z')).toBe('时间无效');
  });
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
  test('参考数据同步使用相对路径并只发送标的和区间', async () => {
    const input = { symbol: '600519.SH', start: '2025-01-01', end: '2025-01-31' };
    const result = { ...input, sessions: 20, actions: 1, calendar: 'cal', events: 'evt' };
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => result });
    vi.stubGlobal('fetch', fetchMock);
    expect(await syncReference(input)).toEqual(result);
    expect(fetchMock).toHaveBeenCalledOnce();
    expect(fetchMock).toHaveBeenCalledWith('/api/v2/hub/reference', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    });
  });
  test('参考数据同步失败显示接口错误', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 503,
        json: async () => ({ detail: '服务不可用' }),
      }),
    );
    await expect(
      syncReference({ symbol: '600519.SH', start: '2025-01-01', end: '2025-01-31' }),
    ).rejects.toThrow('服务不可用');
  });
});
