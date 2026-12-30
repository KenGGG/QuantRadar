export type Query = {
  symbol: string;
  frequency: string;
  source: string;
  start: string;
  end: string;
};
export type Version = {
  symbol: string;
  frequency: string;
  source: string;
  version: number;
  start: string;
  end: string;
  count: number;
  fingerprint: string;
  updated_at: string;
};
export type ReferencePeriod = { symbol: string; start: string; end: string };
export type ReferenceResult = ReferencePeriod & {
  sessions: number;
  actions: number;
  calendar: string;
  events: string;
};
export const sourceLabels: Record<string, string> = {
  qmt_file: 'QMT 本地文件',
  qmt_online: 'QMT 在线',
  hithink: '同花顺本地副本',
};
export const frequencyLabels: Record<string, string> = {
  daily: '日线',
  minute: '分钟',
  finance: '财务',
};
export const stateLabels: Record<string, string> = {
  ready: '可用',
  unknown: '待检测',
  failed: '检测失败',
  unavailable: '不可用',
  needs_key: '需要授权',
  partial: '部分具备',
  missing: '缺失',
};
export const fieldLabels: Record<string, string> = {
  date: '日期',
  time: '时间',
  open: '开盘',
  high: '最高',
  low: '最低',
  close: '收盘',
  volume: '成交量',
  amount: '成交额',
  field: '字段',
  缺少交易日: '缺少交易日',
  offline: '本地',
  online: '在线',
  label: '项目',
  value: '数值',
};
// Stored bars are serialized with sorted keys. Keep the same order as a fresh preview.
export function tableFields(rows: Record<string, unknown>[]): string[] {
  const fields = new Set(rows.flatMap((row) => Object.keys(row)));
  const preferred = ['time', 'date', 'open', 'high', 'low', 'close', 'volume', 'amount'];
  if (fields.has('time') && rows.every((r) => String(r.time).startsWith(String(r.date) + ' '))) {
    fields.delete('date');
  }
  return [
    ...preferred.filter((key) => fields.has(key)),
    ...[...fields].filter((key) => !preferred.includes(key)),
  ];
}
export function label(map: Record<string, string>, key: string, fallback = '未知'): string {
  return map[key] ?? fallback;
}
export function beijingTime(value: string): string {
  if (!/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value)) return '时间未标注时区';
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return '时间无效';
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).formatToParts(date);
  const part = (name: string) => parts.find((p) => p.type === name)?.value ?? '';
  return `${part('year')}-${part('month')}-${part('day')} ${part('hour')}:${part('minute')}（北京时间）`;
}
export function defaultDates(now = new Date()): [string, string] {
  const first = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const last = new Date(now.getFullYear(), now.getMonth(), 0);
  const fmt = (d: Date) =>
    `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  return [fmt(first), fmt(last)];
}
export function inclusiveDays(start: string, end: string): number {
  const parse = (s: string) => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return NaN;
    const value = Date.parse(`${s}T00:00:00Z`);
    return Number.isFinite(value) && new Date(value).toISOString().slice(0, 10) === s ? value : NaN;
  };
  return (parse(end) - parse(start)) / 86400000 + 1;
}
export function validateRange(start: string, end: string, max: number): string {
  const days = inclusiveDays(start, end);
  if (!Number.isFinite(days) || days < 1) return '请选择有效日期范围';
  if (days > max)
    return max === 1 ? '分钟行情只支持单日' : `日期范围不能超过 ${max} 天（含起止日）`;
  return '';
}
export function validate(q: Query): string {
  if (!q.symbol.trim()) return '请输入代码';
  return validateRange(q.start, q.end, q.frequency === 'minute' ? 1 : 3660);
}
export function catalogQuery(v: Version): Query {
  const end = v.end.slice(0, 10);
  if (v.frequency === 'minute')
    return { symbol: v.symbol, source: v.source, frequency: v.frequency, start: end, end };
  const start = v.start.slice(0, 10);
  if (inclusiveDays(start, end) <= 3660)
    return { symbol: v.symbol, source: v.source, frequency: v.frequency, start, end };
  const date = new Date(`${end}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() - 3659);
  return {
    symbol: v.symbol,
    source: v.source,
    frequency: v.frequency,
    start: date.toISOString().slice(0, 10),
    end,
  };
}
export function params(values: Record<string, string>): string {
  return new URLSearchParams(values).toString();
}
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v2/hub${path}`, init);
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      data && typeof data === 'object' && 'detail' in data
        ? (data as { detail: unknown }).detail
        : null;
    throw new Error(
      typeof detail === 'string'
        ? detail
        : detail
          ? JSON.stringify(detail)
          : `请求失败 (${response.status})`,
    );
  }
  return data as T;
}
export function syncReference(period: ReferencePeriod): Promise<ReferenceResult> {
  return request<ReferenceResult>('/reference', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(period),
  });
}
