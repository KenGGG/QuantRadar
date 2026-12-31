import { describe, expect, it } from 'vitest';
import {
  direction,
  matchesSnapshot,
  pricePlot,
  sessionIndex,
  signedPercent,
  type TrendBatch,
} from './advisoryTrends';

const scope = {
  portfolioId: 'portfolio-A',
  signal: { id: 'first', workpaper_digest: 'frozen-observation', trade_date: '2026-12-31' },
};
const dates = ['2026-11-30', '2026-12-01', '2026-12-31'];
const batch: TrendBatch = {
  signal_id: scope.signal.id,
  portfolio_id: scope.portfolioId,
  trade_date: scope.signal.trade_date,
  workpaper_digest: scope.signal.workpaper_digest,
  price_basis: 'unadjusted',
  dates,
  series: {
    '600741.SH': { closes: [10, 10.5, 11], change_pct: 10 },
    '601117.SH': { closes: [8, 8.5, null], change_pct: null },
    '000001.SZ': null,
  },
};

describe('historical price trends', () => {
  it('only accepts a batch from the exact observation, including a replacement on the same day', () => {
    expect(matchesSnapshot(batch, scope)).toBe(true);
    for (const change of [
      { signal_id: 'later' },
      { portfolio_id: 'portfolio-B' },
      { workpaper_digest: 'other' },
      { trade_date: '2027-01-01' },
      { dates: dates.slice(0, 2) },
      { dates: [dates[0], dates[0], dates[2]] },
      { dates: [dates[1], dates[0], dates[2]] },
    ]) {
      expect(matchesSnapshot({ ...batch, ...change }, scope)).toBe(false);
    }
    expect(
      matchesSnapshot(batch, {
        ...scope,
        signal: { ...scope.signal, workpaper_digest: undefined },
      }),
    ).toBe(false);
  });

  it('rejects bad series, invalid prices and a return with a missing endpoint', () => {
    for (const closes of [
      [10, 11],
      [0, 11, 11],
      [10, Infinity, 11],
      [null, 11, 11],
      [10, 11, null],
    ]) {
      const series = { A: { closes, change_pct: 10 } };
      expect(matchesSnapshot({ ...batch, series }, scope)).toBe(false);
    }
  });

  it('leaves breaks and keeps the true session positions even around isolated prices', () => {
    const plot = pricePlot([null, 9, 10, null, 11, null]);
    expect(plot).toMatchObject({ low: 9, high: 11, count: 3 });
    expect(plot?.points.map((p) => p.y)).toEqual([null, 100, 50, null, 0, null]);
    expect(plot?.paths).toEqual(['M20.00,100.00 L40.00,50.00', 'M80.00,0.00h0']);
    expect(pricePlot([null, null])).toBeNull();
    expect(pricePlot([8, 8, 8])?.points.map((p) => p.y)).toEqual([50, 50, 50]);
  });

  it('selects the nearest trading day with clamped ends', () => {
    expect([-0.1, 0, 0.26, 0.51, 0.8, 1.1].map((p) => sessionIndex(p, 3))).toEqual([
      0, 0, 1, 1, 2, 2,
    ]);
  });

  it('distinguishes direction, zero and a missing percentage in both chart sizes', () => {
    const changes = [12.611, -0.65, 0, null];
    expect(changes.map(direction)).toEqual(['up', 'down', 'flat', 'flat']);
    expect(changes.map(signedPercent)).toEqual(['+12.61%', '-0.65%', '0.00%', '—']);
  });
});
