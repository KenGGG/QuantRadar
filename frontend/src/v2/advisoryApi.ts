export type Portfolio = {
  id: string;
  name: string;
  strategy_id: string;
  strategy_name: string;
  revision_id: string;
  revision_number: number;
  tracking_mode: 'white_horse' | 'snapshot';
  initial_cash: number;
  auto_push_enabled: boolean;
  push_time: string;
};
export type PortfolioEntry = Portfolio & {
  signal_count: number;
  execution_count: number;
  last_signal_at: string | null;
  last_kind: string | null;
};
export type StrategyChoice = {
  id: string;
  revision_id: string;
  revision: number;
  name: string;
  run_count: number;
};

export function scoped(path: string, id: string) {
  return path + (path.includes('?') ? '&' : '?') + 'portfolio_id=' + encodeURIComponent(id);
}

export async function advisoryRequest<T>(
  path: string,
  method = 'GET',
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch('/api/v2/advisory' + path, {
    method,
    signal,
    credentials: 'same-origin',
    cache: 'no-store',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const result = await response.json().catch(() => null);
  if (!response.ok || result === null) {
    throw new Error(
      typeof result?.detail === 'string'
        ? result.detail
        : result?.detail
          ? JSON.stringify(result.detail)
          : `请求失败（${response.status}），请重试`,
    );
  }
  return result as T;
}
