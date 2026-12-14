export type Query = { symbol: string; frequency: string; source: string; start: string; end: string };
export function defaultDates(now = new Date()): [string, string] {
  const first = new Date(now.getFullYear(), now.getMonth() - 1, 1);
  const last = new Date(now.getFullYear(), now.getMonth(), 0);
  const fmt = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  return [fmt(first), fmt(last)];
}
export function validate(q: Query): string {
  if (!q.symbol.trim()) return '请输入代码';
  if (!q.start || !q.end || q.start > q.end) return '请选择有效日期范围';
  const days = (Date.parse(q.end) - Date.parse(q.start)) / 86400000;
  if (q.frequency === 'minute' && days !== 0) return '分钟行情只支持单日';
  if (q.frequency === 'daily' && days > 3660) return '日线范围不能超过 3660 天';
  return '';
}
export function params(values: Record<string, string>): string { return new URLSearchParams(values).toString(); }
export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v2/hub${path}`, init);
  const data: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data && typeof data === 'object' && 'detail' in data ? (data as {detail: unknown}).detail : null;
    throw new Error(typeof detail === 'string' ? detail : detail ? JSON.stringify(detail) : `请求失败 (${response.status})`);
  }
  return data as T;
}
