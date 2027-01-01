export type BookFrequency = 'none' | 'daily' | 'weekly' | 'monthly';
export type AllocationInput = { id: string; percent: number | null };

export function bookInputs(
  allocations: AllocationInput[],
  initialCash: number | null,
  frequency: BookFrequency,
  fee: number | null,
) {
  if (allocations.length < 2 || allocations.length > 12)
    throw Error('请选择 2 至 12 个独立策略来源。');
  const weights = allocations.map(({ id, percent }) => {
    if (percent === null || !Number.isFinite(percent) || percent <= 0 || percent > 100)
      throw Error('每项权重须大于 0% 且不超过 100%。');
    return { source_id: id, weight: percent / 100 };
  });
  if (allocations.reduce((total, entry) => total + (entry.percent ?? 0), 0) > 100 + 1e-12)
    throw Error('权重之和不能超过 100%。');
  if (initialCash === null || !Number.isFinite(initialCash) || initialCash <= 0)
    throw Error('初始资金须为有限正数。');
  if (fee === null || !Number.isFinite(fee) || fee < 0 || fee >= 10000)
    throw Error('调资费率须为 0 至不足 10,000 基点。');
  return { allocations: weights, initial_cash: initialCash, frequency, transfer_fee_bps: fee };
}

export function equalAllocations(ids: string[]): AllocationInput[] {
  const base = Math.floor(10_000 / ids.length);
  const extra = 10_000 % ids.length;
  return ids.map((id, index) => ({ id, percent: (base + (index < extra ? 1 : 0)) / 100 }));
}

export function chartPoints(series: { date: string; value: number }[]) {
  const first = Date.parse(series[0].date);
  const last = Date.parse(series[series.length - 1].date);
  const low = series.reduce((min, row) => Math.min(min, row.value), 0);
  const high = series.reduce((max, row) => Math.max(max, row.value), 0);
  const range = high - low || 0.01;
  return {
    high,
    low,
    zero: 12 + (high / range) * 96,
    points: series
      .map(({ date, value }) => {
        const x = 2 + (396 * (Date.parse(date) - first)) / (last - first || 1);
        const y = 12 + (96 * (high - value)) / range;
        return `${x.toFixed(2)},${y.toFixed(2)}`;
      })
      .join(' '),
  };
}
