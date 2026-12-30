import dayjs from 'dayjs';

export const sideLabels = {
  BUY: '买入',
  SELL: '卖出',
  CASH_IN: '入金',
  CASH_OUT: '出金',
  DIVIDEND: '分红',
};
export const statusLabels = { FILLED: '已成交', PARTIAL: '部分成交', SKIPPED: '放弃跟单' };
const labels: Record<string, string> = {
  ...sideLabels,
  ...statusLabels,
  hold: '持有',
  protected: '保护持仓',
  plan: '调仓预案',
  rebalance: '调仓预案',
  maintain: '持仓维持',
  watch: '候选观察',
  snapshot: '持仓快照',
  position: '收盘持仓',
  warning: '数据预警',
  data_warning: '数据预警',
  no_change: '持仓维持',
  sent: '已送达',
  failed: '推送失败',
  pending: '待推送',
  not_sent: '未推送',
  suppressed: '当日已通知，本次未重发',
  pending_run: '等待模拟回测',
  accepted: '已送达',
  rejected: '飞书拒绝',
  unreachable: '连接失败',
  sending: '推送中',
  unknown: '回执待核实',
  qmt_local: '本地 QMT',
  cost_fallback: '成本估算',
  preview: '预览',
  cold: '冷',
  warm: '温',
  hot: '热',
};
export type Side = keyof typeof sideLabels;
export type ExecutionDraft = {
  executed_at: string;
  side: Side;
  execution_status: keyof typeof statusLabels;
  signal_id?: string | null;
  symbol?: string | null;
  name?: string | null;
  price?: number | null;
  shares?: number | null;
  amount?: number | null;
  fee?: number | null;
  note?: string | null;
};

export function advisoryLabel(value?: string | null) {
  if (!value) return '—';
  return labels[value] ?? labels[value.toUpperCase()] ?? labels[value.toLowerCase()] ?? value;
}

export const isTrade = (side?: string) => side === 'BUY' || side === 'SELL';
export const marketLabel = (trading: boolean, closed: boolean) =>
  !trading ? '非交易日，不推送' : closed ? '今日交易日 15:00 后可推送' : '交易日盘中，待收盘';

export function formatNumber(value: unknown, digits = 2) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('zh-CN', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })
    : '—';
}

export function formatPercent(value: unknown) {
  const formatted = formatNumber(value);
  return formatted === '—' ? formatted : formatted + '%';
}

const shanghaiMinute = new Intl.DateTimeFormat('sv-SE', {
  timeZone: 'Asia/Shanghai',
  year: 'numeric',
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

export function formatMinute(value?: string | null) {
  if (!value) return '—';
  const iso = value.replace(' ', 'T');
  const date = new Date(/(?:Z|[+-]\d{2}:?\d{2})$/i.test(iso) ? iso : iso + '+08:00');
  return Number.isFinite(date.getTime()) ? shanghaiMinute.format(date) : '—';
}

export function estimateFee(
  side: Side,
  price: number,
  shares: number,
  executedAt: string,
  symbol?: string | null,
) {
  const amount = price * shares;
  if (!isTrade(side) || !Number.isFinite(amount) || price <= 0 || shares <= 0) return 0;
  const commission = Math.max(5, amount * 0.0003);
  const fund = /^(?:5\d{5}\.SH|1[568]\d{4}\.SZ)$/i.test(symbol?.trim() ?? '');
  const stampDuty =
    side === 'SELL' && !fund
      ? amount * (executedAt.slice(0, 10) >= '2023-08-28' ? 0.0005 : 0.001)
      : 0;
  return Math.round((commission + stampDuty) * 100) / 100;
}

export function validateExecution(draft: ExecutionDraft): string | undefined {
  const minute = draft.executed_at;
  if (
    !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}$/.test(minute) ||
    dayjs(minute).format('YYYY-MM-DDTHH:mm') !== minute
  )
    return '请输入有效的成交日期和时间';
  if (draft.fee != null && (!Number.isFinite(draft.fee) || draft.fee < 0)) return '税费须为非负数';
  if (
    minute < '1990-01-01T00:00' ||
    minute > formatMinute(new Date().toISOString()).replace(' ', 'T')
  ) {
    return '补录时间须为已发生的日期与时间';
  }
  const symbol = draft.symbol?.trim().toUpperCase();
  if (
    (isTrade(draft.side) || (draft.side === 'DIVIDEND' && symbol)) &&
    !/^\d{6}\.(SH|SZ|BJ)$/.test(symbol ?? '')
  ) {
    return '请输入完整证券代码，例如 600519.SH';
  }
  if (isTrade(draft.side)) {
    if (!(typeof draft.price === 'number' && Number.isFinite(draft.price) && draft.price > 0))
      return '成交均价须大于零';
    if (!(
      typeof draft.shares === 'number' &&
      Number.isSafeInteger(draft.shares) &&
      draft.shares > 0
    ))
      return '股数须为正整数';
  } else {
    if (draft.execution_status !== 'FILLED') return '资金记录须为已成交';
    if (!(typeof draft.amount === 'number' && Number.isFinite(draft.amount) && draft.amount > 0))
      return '资金金额须大于零';
  }
  return undefined;
}
