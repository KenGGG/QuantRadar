export type Outcome = 'ranked' | 'missing' | 'rejected' | 'excluded' | 'unknown';
export type Stage = 'base' | 'members' | 'financial' | 'ranked' | 'temperature';
export type Trace = {
  symbol: string;
  name: string;
  board: string;
  st: string | null;
  paused: boolean | null;
  base: boolean;
  close: number | null;
  volume: number | null;
  held_shares: number;
  status: Outcome;
  reasons: string[];
  rank: number | null;
  score: number | null;
  pb_used: number | null;
  cash_ratio: number | null;
  checks: Record<'pb' | 'profit' | 'inflow' | 'cash' | 'roe' | 'growth', boolean | null> | null;
  facts: Record<string, number | null> | null;
};
export type Counts = {
  members: number;
  base: number;
  complete: number;
  missing?: number;
  ranked?: number;
  rejected?: number;
  unknown?: number;
  excluded?: number;
};
export type PaperReference = {
  id: string | number;
  trade_date: string;
  workpaper_digest?: string;
  workpaper_counts?: Counts;
};
export type Paper = {
  digest: string;
  portfolio_id: string;
  revision_number: number;
  trade_date: string;
  run_id: string;
  index: {
    close: number;
    mean_5: number;
    low: number;
    high: number;
    position_pct: number;
    close_position_pct: number;
    rebound_pct: number;
    prior: 'cold' | 'warm' | 'hot';
    regime: 'cold' | 'warm' | 'hot';
    reason: string;
  };
  counts: Counts;
  blockers: string[];
  complete_for_delivery: boolean;
  rows: Trace[];
  closes: { day: string; close: number }[];
  exclusions: Record<string, number>;
  rules: {
    pb: string;
    pb_rounded: boolean;
    cash: number;
    roe: number;
    growth: number;
    score: string;
  };
  minimum_period: number;
};
export const states = {
  ranked: '入选',
  missing: '财务待核验',
  rejected: '条件未通过',
  excluded: '基础剔除',
  unknown: '行情待核验',
};
export const climate = { cold: '冷', warm: '温', hot: '热' };
export function selectRows(rows: Trace[], stage: Stage, search: string, filter: string) {
  const key = search.trim().toUpperCase();
  const group = rows.filter((r) => {
    if (stage === 'ranked') return r.status === 'ranked';
    if (stage === 'members') return true;
    return r.base;
  });
  if (stage === 'ranked') group.sort((a, b) => (a.rank ?? Infinity) - (b.rank ?? Infinity));
  return group
    .map((row, i) => ({ row, index: i + 1 }))
    .filter(({ row }) => {
      if (
        filter &&
        filter !== row.status &&
        !(filter === 'held' && row.held_shares > 0) &&
        !(filter === 'base' && row.base) &&
        row.board !== filter
      )
        return false;
      return (
        !key ||
        [row.name, row.symbol, row.board, ...row.reasons].some((x) => x.toUpperCase().includes(key))
      );
    });
}
export function dateText(value: number | null | undefined) {
  return value ? String(value).replace(/^(\d{4})(\d{2})(\d{2})$/, '$1-$2-$3') : '—';
}
export const tradeState = (r: Trace) =>
  r.paused === true
    ? '停牌或无成交'
    : r.paused === false
      ? '可交易'
      : r.status === 'unknown'
        ? '行情待核验'
        : '未判断';
