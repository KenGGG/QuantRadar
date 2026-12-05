import { useEffect, useState } from 'react';
import { Alert, Button, Input, InputNumber, Space } from 'antd';
import dayjs from 'dayjs';

type Reading = {
  security: string;
  status: string;
  gap_dates?: string[];
  expected_sessions?: number;
  observed_sessions?: number;
  format_diagnostic?: { status: string; volume_scale?: number; amount_scale?: number };
  adjustment_diagnostic?: { status: string; checked_events?: string[] };
};
type Scope = {
  securities: string[];
  start: string;
  end: string;
  reference: string;
  benchmark: string | null;
  warmup_bars: number;
};
type Job = {
  status: string;
  request?: Scope;
  security?: string;
  through?: string;
  error?: string;
  reused?: number;
  fetched?: number;
  result?: { dataset_key: string; reused: number; fetched: number };
};
type Overview = {
  job: Job;
  calendar?: { start: string; end: string; sessions: number; sha256: string };
  weekly_symbols: string[];
  coverage?: {
    securities: Reading[];
    start_date: string;
    end_date: string;
    calendar_error?: string;
  };
  validation?: { securities: Reading[]; archive_run?: string; event_error?: string };
  drift?: {
    checked_at: string;
    as_of: string;
    rows: { file: string; status: string; historical_dates?: string[]; reason?: string }[];
  };
};
const labels: Record<string, string> = {
  running: '采集中',
  completed: '已完成',
  interrupted: '采集中断',
  not_started: '尚未采集',
  unchanged: '一致',
  tail_extended: '仅新增尾部数据',
  historical_drifted: '历史数据变化',
  post_cutoff_changed: '截止日后数据变化',
  missing_or_corrupt: '缺失或损坏',
  limited: '部分覆盖',
  stale: '数据滞后',
  observed: '已覆盖',
  missing: '缺失',
  unverified: '待验证',
  no_event_in_window: '区间内无事件',
  checked: '核对通过',
  failed: '核对失败',
  compatible_with_declared_losses: '符合声明的精度范围',
};
async function request<T>(url: string, body?: unknown): Promise<T> {
  const response = await fetch(
    '/api/v2/data/reliability' + url,
    body === undefined
      ? {}
      : {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) {
    const msg = await response.json().catch(() => ({}));
    throw Error(
      typeof msg.detail === 'string' ? msg.detail : '请求失败（' + response.status + '）',
    );
  }
  return response.json();
}
export default function DataReliability() {
  const [data, setData] = useState<Overview>(),
    [error, setError] = useState(''),
    [busy, setBusy] = useState('');
  const [symbols, setSymbols] = useState('510300.XSHG,000300.XSHG'),
    [end, setEnd] = useState(dayjs().subtract(1, 'day').format('YYYY-MM-DD')),
    [start, setStart] = useState(dayjs().subtract(1, 'month').format('YYYY-MM-DD')),
    [reference, setReference] = useState(end),
    [warmup, setWarmup] = useState(84),
    [benchmark, setBenchmark] = useState('000300.XSHG'),
    [archive, setArchive] = useState('');
  const load = () => request<Overview>('').then(setData);
  useEffect(() => {
    load().catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    if (data?.job.status !== 'running') return;
    const t = setInterval(() => load().catch((e) => setError(e.message)), 3000);
    return () => clearInterval(t);
  }, [data?.job.status]);
  const scope: Scope = {
    securities: [
      ...new Set(
        symbols
          .trim()
          .split(/[,，\s]+/)
          .filter(Boolean),
      ),
    ],
    start,
    end,
    reference,
    warmup_bars: warmup,
    benchmark: benchmark || null,
  };
  async function action(name: string, body: unknown) {
    setBusy(name);
    setError('');
    try {
      await request('/' + name, body);
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy('');
    }
  }
  const job = data?.job;
  return (
    <section className="qr-panel">
      <h2>历史数据准备与核验</h2>
      {error && <Alert type="error" message={error} closable onClose={() => setError('')} />}
      <div className="qr-input-grid">
        <label>
          证券代码
          <Input value={symbols} onChange={(e) => setSymbols(e.target.value)} />
        </label>
        <label>
          开始日期
          <Input type="date" value={start} onChange={(e) => setStart(e.target.value)} />
        </label>
        <label>
          结束日期
          <Input type="date" value={end} onChange={(e) => setEnd(e.target.value)} />
        </label>
        <label>
          复权基准日
          <Input type="date" value={reference} onChange={(e) => setReference(e.target.value)} />
        </label>
        <label>
          预热交易日
          <InputNumber min={60} max={5000} value={warmup} onChange={(v) => v && setWarmup(v)} />
        </label>
        <label>
          回测基准
          <Input value={benchmark} onChange={(e) => setBenchmark(e.target.value)} />
        </label>
      </div>
      <Space wrap>
        <Button onClick={() => setSymbols(data?.weekly_symbols.join(',') || symbols)}>
          使用周度项目标的
        </Button>
        <Button
          disabled={!!busy}
          loading={busy === 'calendar'}
          onClick={() => action('calendar', scope)}
        >
          归档官方日历
        </Button>
        <Button
          disabled={!!busy}
          loading={busy === 'coverage'}
          onClick={() => action('coverage', scope)}
        >
          检查本地覆盖
        </Button>
        <Button
          type="primary"
          disabled={!!busy || job?.status === 'running'}
          onClick={() => action('acquire', scope)}
        >
          采集缺口并准备回测
        </Button>
      </Space>
      {job && (
        <p>
          采集状态 · {labels[job.status] ?? job.status} {job.security} {job.through}
          {job.reused !== undefined && ' · 复用 ' + (job.result?.reused ?? job.reused) + ' 个断点'}
          {job.error && ' · ' + job.error}
          {job.status === 'interrupted' && job.request && (
            <Button disabled={!!busy} onClick={() => action('acquire', job.request)}>
              按原参数续传
            </Button>
          )}
          {job.result && (
            <>
              <br />
              已发布缓存 <code>{job.result.dataset_key}</code>
            </>
          )}
        </p>
      )}
      {data?.calendar && (
        <p>
          官方交易日历 · {data.calendar.start} 至 {data.calendar.end} · {data.calendar.sessions}{' '}
          个交易日
        </p>
      )}
      {data?.coverage && (
        <details>
          <summary>
            覆盖检查 · {data.coverage.start_date} 至 {data.coverage.end_date} ·{' '}
            {data.coverage.securities.length} 只
          </summary>
          {data.coverage.calendar_error && <p>{data.coverage.calendar_error}</p>}
          {data.coverage.securities.map((r) => (
            <p key={r.security}>
              {r.security} · {labels[r.status] ?? r.status} · {r.observed_sessions ?? 0}/
              {r.expected_sessions ?? 0} 个交易日 {r.gap_dates?.join('、')}
            </p>
          ))}
        </details>
      )}
      <h3>单位、复权与源文件</h3>
      <Space wrap>
        <Input
          aria-label="参考回测运行 ID"
          placeholder="参考回测 ID（默认最近归档）"
          value={archive}
          onChange={(e) => setArchive(e.target.value)}
        />
        <Button
          disabled={!!busy}
          loading={busy === 'validate'}
          onClick={() => action('validate', { ...scope, archive_run: archive || null })}
        >
          对照归档行情
        </Button>
        <Button disabled={!!busy} loading={busy === 'drift'} onClick={() => action('drift', {})}>
          扫描周度项目源文件
        </Button>
      </Space>
      {data?.validation && (
        <details open>
          <summary>行情核对 · {data.validation.archive_run ?? '无参考归档'}</summary>
          {data.validation.event_error && <p>{data.validation.event_error}</p>}
          {data.validation.securities.map((r) => (
            <p key={r.security}>
              {r.security} · 单位{' '}
              {labels[r.format_diagnostic?.status ?? 'unverified'] ?? r.format_diagnostic?.status}
              {r.format_diagnostic?.volume_scale &&
                '（量 ×' +
                  r.format_diagnostic.volume_scale +
                  '、额 ×' +
                  r.format_diagnostic.amount_scale +
                  '）'}{' '}
              · 复权{' '}
              {labels[r.adjustment_diagnostic?.status ?? 'unverified'] ??
                r.adjustment_diagnostic?.status}
            </p>
          ))}
        </details>
      )}
      {data?.drift && (
        <details>
          <summary>
            周度项目 · 截至 {data.drift.as_of} ·{' '}
            {data.drift.rows.filter((r) => r.status !== 'unchanged').length} 项变化或缺口
          </summary>
          {data.drift.rows.map((r) => (
            <p key={r.file}>
              {r.file} · {labels[r.status]} {r.historical_dates?.join('、') || r.reason}
            </p>
          ))}
        </details>
      )}
    </section>
  );
}
