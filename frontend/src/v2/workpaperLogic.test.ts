import { describe, expect, it } from 'vitest';
import { dateText, selectRows, tradeState, type Trace } from './workpaperLogic';

const rows: Trace[] = (
  [
    {
      symbol: '000001.SZ',
      name: '样本甲',
      board: '深市主板',
      status: 'ranked',
      rank: 2,
      base: true,
      held_shares: 100,
      reasons: [],
      paused: false,
    },
    {
      symbol: '001248.SZ',
      name: '缺项',
      board: '深市主板',
      status: 'missing',
      base: true,
      reasons: ['缺少报告期'],
      paused: false,
    },
    {
      symbol: '300001.SZ',
      name: '样本乙',
      board: '创业板',
      status: 'excluded',
      base: false,
      reasons: ['创业板'],
      paused: null,
    },
    {
      symbol: '600001.SH',
      name: '样本丙',
      board: '沪市主板',
      status: 'ranked',
      rank: 1,
      base: true,
      reasons: [],
      paused: false,
    },
    {
      symbol: '600002.SH',
      name: '未过',
      board: '沪市主板',
      status: 'rejected',
      base: true,
      reasons: ['PB 不在 (0, 1) 内'],
      paused: false,
    },
    {
      symbol: '600003.SH',
      name: '无日线',
      board: '沪市主板',
      status: 'unknown',
      base: false,
      reasons: ['日线缺失'],
      paused: null,
    },
  ] satisfies Partial<Trace>[]
).map((row) => ({
  st: '',
  close: null,
  volume: null,
  held_shares: 0,
  facts: null,
  checks: null,
  pb_used: null,
  cash_ratio: null,
  score: null,
  rank: null,
  ...row,
}));
describe('White Horse workpaper', () => {
  it('keeps all base rows including unscored ones before ranking', () => {
    expect(selectRows(rows, 'base', '', '').map((x) => x.row.name)).toEqual([
      '样本甲',
      '缺项',
      '样本丙',
      '未过',
    ]);
    expect(selectRows(rows, 'financial', 'PB', 'rejected')[0]?.index).toBe(4);
    expect(selectRows(rows, 'base', '报告期', 'missing')[0]?.index).toBe(2);
  });
  it('keeps frozen ranks while searching and never sorts the source array', () => {
    expect(selectRows(rows, 'ranked', '', '').map((x) => x.row.name)).toEqual(['样本丙', '样本甲']);
    expect(selectRows(rows, 'ranked', ' 000001.sz ', 'held')[0]?.index).toBe(2);
    expect(rows[0].name).toBe('样本甲');
  });
  it('shows board exclusions and unverified quotes separately', () => {
    expect(selectRows(rows, 'members', '', '创业板')[0]?.row.name).toBe('样本乙');
    expect(selectRows(rows, 'members', '', 'unknown')).toHaveLength(1);
    expect(selectRows(rows, 'members', '', 'base')).toHaveLength(4);
    expect(tradeState(rows[2])).toBe('未判断');
    expect(tradeState(rows[5])).toBe('行情待核验');
    expect(tradeState({ ...rows[0], paused: true })).toBe('停牌或无成交');
    expect(dateText(20260930)).toBe('2026-09-30');
    expect(dateText(null)).toBe('—');
  });
});
