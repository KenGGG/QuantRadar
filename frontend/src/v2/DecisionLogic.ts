// Pure helpers for the decision cockpit / portfolio. The contract lives in
// ops/qrd1/contract.md: all ratios are decimals, drawdown is a non-negative
// loss magnitude, money is in yuan, shares are signed integers and dates are
// YYYY-MM-DD. Nothing here calls the network or fabricates trades.

export type BudgetKey = 'rotation' | 'trend' | 'bond';
export type Budgets = Record<BudgetKey, number>;

export const BUDGET_KEYS: BudgetKey[] = ['rotation', 'trend', 'bond'];
export const BUDGET_LABELS: Record<BudgetKey, string> = {
  rotation: '强弱轮动',
  trend: '均线趋势',
  bond: '国债常持',
};
export const DEFAULT_BUDGETS: Budgets = { rotation: 0.7, trend: 0, bond: 0.3 };
export const STRATEGY_LABELS: Record<string, string> = {
  rotation: '强弱轮动',
  trend: '均线趋势',
  bond: '国债常持',
};

export interface Signal {
  strategy: string;
  targets: Record<string, number>;
  reason: string;
}
export interface Position {
  symbol: string;
  shares: number;
  weight: number;
  target: number;
  parts: Record<string, number>;
}
export interface Order {
  symbol: string;
  shares: number;
  reason: string;
}
export type FillStatus = 'filled' | 'partial' | 'rejected';
export interface Fill {
  signal_date: string;
  symbol: string;
  requested: number;
  shares: number;
  price: number | null;
  fee: number;
  status: FillStatus;
  reason: string;
}
export type DayState = 'plan' | 'hold' | 'blocked';
export interface DecisionDay {
  date: string;
  equity: number;
  cash: number;
  drawdown: number;
  state: DayState;
  issues: string[];
  signals: Signal[];
  positions: Position[];
  orders: Order[];
  fills: Fill[];
}
export interface DecisionMetrics {
  total_return: number;
  max_drawdown: number;
  fees: number;
  fill_count: number;
}
export interface RegistryEntry {
  id: string;
  name: string;
  rule: string;
  revision: number | string;
}
export interface Comparison {
  label: string;
  total_return: number;
  max_drawdown: number;
  fees: number;
  fill_count: number;
}
export interface DecisionSource {
  label: string;
  start: string;
  end: string;
  hash: string;
  warnings: string[];
}
export interface DecisionResponse {
  version: number;
  mode: string;
  initial_cash: number;
  threshold: number;
  budgets: Budgets;
  registry: RegistryEntry[];
  instruments: Record<string, string>;
  source: DecisionSource;
  days: DecisionDay[];
  metrics: DecisionMetrics;
  run_id: string;
  comparisons: Comparison[];
}

const EPS = 1e-9;
export const sumBudgets = (b: Budgets): number =>
  BUDGET_KEYS.reduce((s, k) => s + (Number.isFinite(b?.[k]) ? b[k] : 0), 0);

/** Fraction of capital left in cash after the three strategy budgets. */
export function unallocatedCash(b: Budgets): number {
  return Math.max(0, 1 - sumBudgets(b));
}

/**
 * Validate a budget form. Returns a Chinese reason on failure, null when OK.
 * Each weight must be a finite number in [0, 1] and the sum must not exceed 1;
 * the remainder is unallocated cash.
 */
export function validateBudgets(input: unknown): string | null {
  if (!input || typeof input !== 'object') return '预算必须是包含 rotation、trend、bond 的对象';
  const obj = input as Record<string, unknown>;
  for (const key of BUDGET_KEYS) {
    if (!(key in obj)) return `缺少策略预算：${key}`;
    const value = obj[key];
    if (typeof value !== 'number' || !Number.isFinite(value)) return `${BUDGET_LABELS[key]}预算必须是有效数字`;
    if (value < 0 || value > 1) return `${BUDGET_LABELS[key]}预算必须在 0% 到 100% 之间`;
  }
  const total = BUDGET_KEYS.reduce((s, k) => s + (obj[k] as number), 0);
  if (total > 1 + EPS) return '三项预算合计不能超过 100%（剩余为未分配现金）';
  return null;
}

/** Convert an integer percentage from the form into a decimal budget. */
export function percentToBudget(percent: number): number {
  if (!Number.isFinite(percent)) return 0;
  return Math.min(1, Math.max(0, percent / 100));
}
export function budgetToPercent(budget: number): number {
  if (!Number.isFinite(budget)) return 0;
  return Math.round(budget * 10000) / 100;
}

export function formatPercent(value: number, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const p = value * 100;
  const sign = p > 0 ? '+' : '';
  return `${sign}${p.toFixed(digits)}%`;
}
/** Drawdown is stored as a positive loss magnitude; display it as a loss. */
export function formatDrawdown(value: number, digits = 2): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `-${(Math.abs(value) * 100).toFixed(digits)}%`;
}
/** Percent without a leading '+', for thresholds and screening lines. */
export function plainPercent(value: number, digits = 0): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return `${(value * 100).toFixed(digits)}%`;
}

export function formatMoney(value: number): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  const [whole, frac] = Math.abs(value).toFixed(2).split('.');
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${value < 0 ? '-' : ''}¥${grouped}.${frac}`;
}
export function formatSignedShares(value: number): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return value > 0 ? `+${value}` : String(value);
}
/** Plain share count for real holdings: positive shares never carry a '+'. */
export function formatShares(value: number): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
  return String(value);
}
/** Clear Chinese action for an order/receipt signed share count. */
export function shareAction(shares: number): string {
  return shares > 0 ? '买入' : shares < 0 ? '卖出' : '—';
}

const STATE_LABELS: Record<DayState, string> = {
  plan: '计划调仓',
  hold: '维持持有',
  blocked: '暂停核验',
};
export function stateLabel(state: DayState): string {
  return STATE_LABELS[state] ?? state;
}
const STATE_COLORS: Record<DayState, string> = {
  plan: 'blue',
  hold: 'green',
  blocked: 'red',
};
export function stateColor(state: DayState): string {
  return STATE_COLORS[state] ?? 'default';
}
const FILL_LABELS: Record<FillStatus, string> = {
  filled: '已成交',
  partial: '部分成交',
  rejected: '已拒绝',
};
export function fillStatusLabel(status: FillStatus): string {
  return FILL_LABELS[status] ?? status;
}
export function fillStatusColor(status: FillStatus): string {
  return status === 'filled' ? 'green' : status === 'partial' ? 'gold' : 'red';
}
export function strategyName(id: string): string {
  return STRATEGY_LABELS[id] ?? id;
}

export function defaultDate(days: DecisionDay[]): string {
  return days.length ? days[days.length - 1].date : '';
}
export function findDay(days: DecisionDay[], date: string): DecisionDay | null {
  return days.find((d) => d.date === date) ?? null;
}
export function nextDate(days: DecisionDay[], date: string): string {
  const i = days.findIndex((d) => d.date === date);
  return i >= 0 && i + 1 < days.length ? days[i + 1].date : '';
}
export function previousDate(days: DecisionDay[], date: string): string {
  const i = days.findIndex((d) => d.date === date);
  return i > 0 ? days[i - 1].date : '';
}

/**
 * Next-day receipts for a signal date: fills are booked at the open of the
 * following trading day and carry the signal_date of the plan that caused
 * them. Rejected fills are kept for traceability.
 */
export function fillsForSignal(days: DecisionDay[], signalDate: string): Fill[] {
  const result: Fill[] = [];
  for (const day of days) {
    for (const fill of day.fills) {
      if (fill.signal_date === signalDate) result.push(fill);
    }
  }
  return result;
}

/** Only trading days up to and including the selected date. */
export function daysUpTo(days: DecisionDay[], date: string): DecisionDay[] {
  return days.filter((d) => d.date <= date);
}

/** Most recent rebalance (plan) days up to the selected date, newest first. */
export function recentRebalances(days: DecisionDay[], limit = 6, asOf?: string): DecisionDay[] {
  if (limit <= 0) return [];
  const source = asOf ? daysUpTo(days, asOf) : days;
  return source.filter((d) => d.state === 'plan').slice(-limit).reverse();
}

export function equityCurve(days: DecisionDay[]): { date: string; equity: number; drawdown: number }[] {
  return days.map((d) => ({ date: d.date, equity: d.equity, drawdown: d.drawdown }));
}

export interface AsOfMetrics {
  asOf: string;
  total_return: number;
  max_drawdown: number;
  fees: number;
  fill_count: number;
  equity: number;
}

/**
 * Metrics truncated at the selected signal date. Nothing after that date --
 * equity, fills or screening conclusions -- may influence these numbers.
 * `fill_count` counts completed fills (filled/partial); rejected fills stay
 * visible in receipts but are not counted as completed trades.
 */
export function asOfMetrics(days: DecisionDay[], date: string, initialCash = 100000): AsOfMetrics {
  const upto = daysUpTo(days, date);
  const last = upto[upto.length - 1] ?? null;
  const fills = upto.flatMap((d) => d.fills);
  return {
    asOf: last ? last.date : date,
    total_return: last && initialCash > 0 ? last.equity / initialCash - 1 : 0,
    max_drawdown: upto.reduce((max, d) => Math.max(max, Number.isFinite(d.drawdown) ? d.drawdown : 0), 0),
    fees: fills.reduce((sum, f) => sum + (Number.isFinite(f.fee) ? f.fee : 0), 0),
    fill_count: fills.filter((f) => f.status === 'filled' || f.status === 'partial').length,
    equity: last ? last.equity : 0,
  };
}

/** Data-quality / suspension issues that block or qualify a day's plan. */
export function riskNotes(day: DecisionDay | null): string[] {
  return day ? [...day.issues] : [];
}
export function hasNoSignal(day: DecisionDay | null): boolean {
  return !!day && day.signals.length === 0;
}
export function signalTargets(signal: Signal): string {
  return Object.entries(signal.targets ?? {})
    .map(([symbol, weight]) => `${symbol} ${(weight * 100).toFixed(0)}%`)
    .join('、');
}

/** Only real holdings count; a pending-buy zero-share row is not a position. */
export function holdingCount(positions: Position[]): number {
  return (positions ?? []).filter((p) => Number.isFinite(p.shares) && p.shares > 0).length;
}

/** An unfilled or partial exit leaves shares in the account even at zero target. */
export function closingPositions(day: DecisionDay | null): Position[] {
  return day?.positions.filter((p) => p.shares > 0 || p.target > 0) ?? [];
}

export interface NetOrderLeg {
  symbol: string;
  shares: number; // signed: positive = net buy, negative = net sell
}
/** Net the day's orders by symbol so the summary shows one leg per direction. */
export function netOrderLegs(orders: Order[]): { buys: NetOrderLeg[]; sells: NetOrderLeg[] } {
  const net = new Map<string, number>();
  for (const order of orders ?? []) {
    if (!Number.isFinite(order.shares)) continue;
    net.set(order.symbol, (net.get(order.symbol) ?? 0) + order.shares);
  }
  const buys: NetOrderLeg[] = [];
  const sells: NetOrderLeg[] = [];
  for (const [symbol, shares] of net) {
    if (shares > 0) buys.push({ symbol, shares });
    else if (shares < 0) sells.push({ symbol, shares });
  }
  return { buys, sells };
}

/** Sub-strategy budget is an account-level cap, never the whole portfolio. */
export function signalBudgetNote(budget: number): string {
  const percent = Number.isFinite(budget) ? budget * 100 : 0;
  return percent <= 0 ? '本策略预算 0% · 仅观察' : `本策略预算 ${percent.toFixed(0)}%（整户上限）`;
}

/** Targets are weights inside the sub-strategy, not whole-account weights. */
export function signalTargetNote(targets: Record<string, number>): string {
  const entries = Object.entries(targets ?? {});
  if (!entries.length) return '退到现金';
  return entries
    .map(([symbol, weight]) => `${symbol} 占本策略 ${(Number.isFinite(weight) ? weight * 100 : 0).toFixed(0)}%`)
    .join('；');
}

/** A missing, non-finite or negative value can never pass the screening line. */
export function withinScreeningLine(maxDrawdown: number, threshold: number): boolean {
  if (typeof maxDrawdown !== 'number' || !Number.isFinite(maxDrawdown) || maxDrawdown < 0) return false;
  if (typeof threshold !== 'number' || !Number.isFinite(threshold) || threshold < 0) return false;
  return maxDrawdown <= threshold + 1e-12;
}

export interface DrawdownEpisode {
  peakDate: string;
  troughDate: string;
  peakEquity: number;
  troughEquity: number;
  loss: number;
  relative: number;
}

/**
 * Largest close-to-close decline by relative drop (peak-equity)/peak, matching
 * the backend max-drawdown convention; the yuan loss is reported for that
 * episode. Equal peaks or equal ratios keep the earlier occurrence.
 */
export function drawdownEpisode(days: DecisionDay[]): DrawdownEpisode {
  if (!days.length) {
    return { peakDate: '', troughDate: '', peakEquity: 0, troughEquity: 0, loss: 0, relative: 0 };
  }
  let peak = Number.isFinite(days[0].equity) ? days[0].equity : 0;
  let peakDate = days[0].date;
  let worst: DrawdownEpisode = {
    peakDate,
    troughDate: days[0].date,
    peakEquity: peak,
    troughEquity: peak,
    loss: 0,
    relative: 0,
  };
  for (const day of days.slice(1)) {
    const equity = Number.isFinite(day.equity) ? day.equity : peak;
    if (equity > peak) {
      peak = equity;
      peakDate = day.date;
    }
    const loss = Math.max(0, peak - equity);
    const relative = peak > 0 ? loss / peak : 0;
    if (relative > worst.relative + 1e-12) {
      worst = {
        peakDate,
        troughDate: day.date,
        peakEquity: peak,
        troughEquity: equity,
        loss,
        relative,
      };
    }
  }
  return worst;
}
