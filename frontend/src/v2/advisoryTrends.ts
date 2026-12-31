import type { PaperReference } from './workpaperLogic';

export type Trend = { closes: (number | null)[]; change_pct: number | null };
export type TrendBatch = {
  signal_id: string;
  portfolio_id: string;
  workpaper_digest: string;
  trade_date: string;
  price_basis: 'unadjusted';
  dates: string[];
  series: Record<string, Trend | null>;
};
export type TrendScope = { portfolioId: string; signal: PaperReference };

export function matchesSnapshot(batch: TrendBatch, { portfolioId, signal }: TrendScope) {
  return (
    batch.portfolio_id === portfolioId &&
    batch.signal_id === String(signal.id) &&
    !!signal.workpaper_digest &&
    batch.workpaper_digest === signal.workpaper_digest &&
    batch.trade_date === signal.trade_date &&
    batch.price_basis === 'unadjusted' &&
    batch.dates.length >= 2 &&
    batch.dates[batch.dates.length - 1] === signal.trade_date &&
    batch.dates.every((day, i) => i === 0 || day > batch.dates[i - 1]) &&
    Object.values(batch.series).every(
      (s) =>
        s === null ||
        (s.closes.length === batch.dates.length &&
          s.closes.every((v) => v === null || (Number.isFinite(v) && v > 0)) &&
          (s.change_pct === null ||
            (Number.isFinite(s.change_pct) &&
              s.closes[0] !== null &&
              s.closes[s.closes.length - 1] !== null))),
    )
  );
}

export const direction = (v: number | null) =>
  v === null || v === 0 ? 'flat' : v > 0 ? 'up' : 'down';

export function signedPercent(v: number | null) {
  return v === null ? '—' : (v > 0 ? '+' : '') + v.toFixed(2) + '%';
}

export function sessionIndex(fraction: number, count: number) {
  return Math.round(Math.max(0, Math.min(1, fraction)) * (count - 1));
}

// Keep the original x position of every session. A missing price interrupts
// the line, including a missing final day on an old observation.
export function pricePlot(prices: Trend['closes']) {
  const valid = prices.filter((v): v is number => v !== null);
  if (valid.length === 0) return null;
  const low = Math.min(...valid);
  const high = Math.max(...valid);
  const points = prices.map((v, i) => ({
    x: (100 * i) / Math.max(1, prices.length - 1),
    y: v === null ? null : high === low ? 50 : (100 * (high - v)) / (high - low),
  }));
  const segments: string[][] = [];
  points.forEach(({ x, y }, i) => {
    if (y === null) return;
    if (i === 0 || points[i - 1].y === null) segments.push([]);
    segments[segments.length - 1].push(x.toFixed(2) + ',' + y.toFixed(2));
  });
  // Zero-length round-capped lines preserve isolated trading days.
  const paths = segments.map((s) => 'M' + s.join(' L') + (s.length === 1 ? 'h0' : ''));
  return { points, paths, low, high, count: valid.length };
}
