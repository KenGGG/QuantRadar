import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Checkbox } from 'antd';
import {
  beijingTime,
  catalogQuery,
  defaultDates,
  fieldLabels,
  frequencyLabels,
  label,
  params,
  request,
  sourceLabels,
  stateLabels,
  syncReference,
  tableFields,
  validate,
  validateRange,
  type Query,
  type ReferenceResult,
  type Version,
} from './dataHubLogic';
import './dataHub.css';

type Row = Record<string, string | number | null>;
type Result = {
  rows?: Row[];
  notes?: string[];
  summary?: string;
  count?: number;
  version?: number;
  items?: { name: string; state: string; detail: string }[];
  differences?: Row[];
  matched?: number;
  issues?: string[];
};
type Status = {
  sources: { id: string; label: string; state: string; detail: string }[];
  inventory: { market: string; frequency: string; files: number }[];
  catalog: Version[];
  notices: string[];
};
type SyncResult = Version & { inserted: number; corrected: number; unchanged: number };
const needLabels: Record<string, string> = {
  daily: '日线',
  minute: '分钟',
  finance: '财报',
  index: '指数成分',
  universe: '股票池',
  industry: '行业',
  events: '事件',
  calendar: '交易日历',
};
function Rows({ rows }: { rows: Row[] }) {
  if (!rows.length) return <p className="hub-muted">没有记录</p>;
  const keys = tableFields(rows);
  const dated = keys[0] === 'date' || keys[0] === 'time';
  return (
    <div className="hub-scroll">
      <table className={dated ? 'hub-dated' : undefined}>
        <thead>
          <tr>
            {keys.map((k) => (
              <th key={k}>{label(fieldLabels, k, '其他字段')}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {keys.map((k) => (
                <td key={k} title={k === 'time' ? String(r[k]) : undefined}>
                  {k === 'time' && dated
                    ? String(r[k]).replace(/^\d{4}-\d{2}-\d{2} /, '')
                    : k === 'field' && typeof r[k] === 'string'
                      ? label(fieldLabels, r[k] as string, '其他字段')
                      : String(r[k] ?? '—')}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
function Notes({ items }: { items?: string[] }) {
  return (
    <>
      {items?.map((text, i) => (
        <p className="hub-muted" key={i}>
          {text}
        </p>
      ))}
    </>
  );
}
function Scope({ q }: { q: Query }) {
  return (
    <p className="hub-scope">
      {q.symbol.trim().toUpperCase()} · {label(sourceLabels, q.source, '未知来源')} ·{' '}
      {label(frequencyLabels, q.frequency, '未知频率')} · {q.start} 至 {q.end}
    </p>
  );
}
export default function DataHub() {
  const [start, end] = defaultDates();
  const [q, setQ] = useState<Query>({
    symbol: '',
    start,
    end,
    source: 'qmt_file',
    frequency: 'daily',
  });
  const [status, setStatus] = useState<Status>();
  const [error, setError] = useState('');
  const [health, setHealth] = useState<{ state: string; detail: string }>();
  const [bars, setBars] = useState<Result>();
  const [comparison, setComparison] = useState<Result>();
  const [history, setHistory] = useState<Result>();
  const [check, setCheck] = useState<Result>();
  const [reference, setReference] = useState<ReferenceResult>();
  const [versions, setVersions] = useState<Version[]>([]);
  const [versionsLoaded, setVersionsLoaded] = useState(false);
  const [version, setVersion] = useState('');
  const [barsStored, setBarsStored] = useState(false);
  const [batch, setBatch] = useState<SyncResult>();
  const [kind, setKind] = useState('index');
  const [table, setTable] = useState('7002');
  const [asOf, setAsOf] = useState(end);
  const [needs, setNeeds] = useState<string[]>(['daily']);
  const [page, setPage] = useState(0);
  const [busy, setBusy] = useState(true);
  const lock = useRef(true);
  useEffect(() => {
    let active = true;
    request<Status>('/status')
      .then((data) => {
        if (active) setStatus(data);
      })
      .catch((e) => {
        if (active) setError(e instanceof Error ? e.message : '状态读取失败');
      })
      .finally(() => {
        if (active) {
          lock.current = false;
          setBusy(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);
  const clearResults = () => {
    setBars(undefined);
    setComparison(undefined);
    setHistory(undefined);
    setCheck(undefined);
    setReference(undefined);
    setVersions([]);
    setVersionsLoaded(false);
    setVersion('');
    setBatch(undefined);
    setPage(0);
    setError('');
  };
  const update = (key: keyof Query, value: string) => {
    if (lock.current) return;
    clearResults();
    setQ((x) => ({ ...x, [key]: value }));
  };
  const run = async (clear: () => void, fn: () => Promise<void>) => {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    clear();
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : '请求失败');
    } finally {
      lock.current = false;
      setBusy(false);
    }
  };
  const query = () => {
    const v = { ...q, symbol: q.symbol.trim().toUpperCase() };
    const problem = validate(v);
    if (problem) throw new Error(problem);
    return v;
  };
  const period = (max: number) => {
    const symbol = q.symbol.trim().toUpperCase();
    if (!symbol) throw new Error('请输入代码');
    const problem = validateRange(q.start, q.end, max);
    if (problem) throw new Error(problem);
    return { symbol, start: q.start, end: q.end };
  };
  const preview = (stored = false) =>
    run(
      () => {
        setBars(undefined);
        setPage(0);
      },
      async () => {
        const v = query();
        setBarsStored(stored);
        setBars(
          await request<Result>(
            `/bars?${params(v)}${stored ? `&stored=true${version ? `&version=${encodeURIComponent(version)}` : ''}` : ''}`,
          ),
        );
      },
    );
  const selectCatalog = (v: Version) => {
    if (lock.current) return;
    clearResults();
    setQ(catalogQuery(v));
  };
  return (
    <section className="data-hub">
      <header>
        <h1>数据中心</h1>
        <p>查看本地覆盖、行情版本与研究所需数据。在线访问与入库均需手动触发。</p>
      </header>
      {error && (
        <Alert
          className="hub-section"
          type="error"
          message={error}
          showIcon
          closable
          onClose={() => setError('')}
        />
      )}
      <Card className="hub-section hub-overview" size="small">
        <div className="hub-overview-bar">
          <div className="hub-sources">
            {['qmt_file', 'qmt_online', 'hithink'].map((id) => {
              const source = status?.sources.find((s) => s.id === id);
              const state =
                id === 'qmt_online' && health ? health.state : (source?.state ?? 'unknown');
              const badge = ['ready', 'unavailable', 'needs_key', 'failed'].includes(state)
                ? state === 'failed'
                  ? 'unavailable'
                  : state
                : 'unknown';
              return (
                <div className="hub-source" key={id}>
                  <strong>
                    {label(sourceLabels, id, '其他来源')}
                    {id === 'qmt_online' && health ? '（上次检测）' : ''}
                  </strong>
                  <span className={`hub-badge hub-badge-${badge}`}>
                    {label(stateLabels, state)}
                  </span>
                </div>
              );
            })}
          </div>
          <Button
            disabled={busy}
            onClick={() =>
              run(
                () => setHealth(undefined),
                async () => {
                  try {
                    setHealth(await request<{ state: string; detail: string }>('/health'));
                  } catch (e) {
                    setHealth({ state: 'failed', detail: '检测失败，请查看错误信息。' });
                    throw e;
                  }
                },
              )
            }
          >
            手动检测连接
          </Button>
        </div>
        <details className="hub-details">
          <summary>来源详情与本地文件数</summary>
          {status?.sources.map((s) => (
            <p key={s.id}>
              {label(sourceLabels, s.id, '其他来源')}：
              {s.id === 'qmt_online' && health ? health.detail : s.detail}
            </p>
          ))}
          {health && !status?.sources.some((s) => s.id === 'qmt_online') && (
            <p>QMT 在线：{health.detail}</p>
          )}
          <div className="hub-inventory">
            <strong>本地文件数</strong>
            <div className="hub-scroll">
              <table>
                <thead>
                  <tr>
                    <th>市场</th>
                    <th>日线</th>
                    <th>分钟</th>
                    <th>财务</th>
                  </tr>
                </thead>
                <tbody>
                  {[
                    ['SH', '沪市'],
                    ['SZ', '深市'],
                    ['BJ', '北市'],
                  ].map(([market, name]) => (
                    <tr key={market}>
                      <th>{name}</th>
                      {['daily', 'minute', 'finance'].map((f) => (
                        <td key={f}>
                          {status?.inventory.find(
                            (x) => x.market.toUpperCase() === market && x.frequency === f,
                          )?.files ?? '—'}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <Notes items={status?.notices} />
        </details>
      </Card>
      <Card className="hub-section" title="查询条件" size="small">
        <fieldset className="hub-fieldset" disabled={busy}>
          <div className="hub-fields">
            <label>
              代码
              <input
                id="hub-symbol"
                value={q.symbol}
                placeholder="例如 600519.SH"
                onChange={(e) => update('symbol', e.target.value)}
              />
            </label>
            <label>
              开始
              <input
                id="hub-start"
                type="date"
                value={q.start}
                onChange={(e) => update('start', e.target.value)}
              />
            </label>
            <label>
              结束
              <input
                id="hub-end"
                type="date"
                value={q.end}
                onChange={(e) => update('end', e.target.value)}
              />
            </label>
            <label>
              频率
              <select value={q.frequency} onChange={(e) => update('frequency', e.target.value)}>
                <option value="daily">日线</option>
                <option value="minute">分钟</option>
              </select>
            </label>
            <label>
              来源
              <select value={q.source} onChange={(e) => update('source', e.target.value)}>
                <option value="qmt_file">QMT 本地文件</option>
                <option value="qmt_online">QMT 在线</option>
                <option value="hithink">同花顺本地副本</option>
              </select>
            </label>
          </div>
        </fieldset>
        <p className="hub-muted">
          日线最多 3660 天，分钟只支持单日；同花顺仅可查看已导入的本地副本。
        </p>
      </Card>
      <Card className="hub-section" title="行情与版本" size="small">
        <div className="hub-actions">
          <Button type="primary" disabled={busy} onClick={() => preview(q.source === 'hithink')}>
            预览行情
          </Button>
          <Button
            disabled={busy || q.source === 'hithink'}
            onClick={() =>
              run(
                () => {
                  setBatch(undefined);
                  setBars(undefined);
                  setVersions([]);
                  setVersionsLoaded(false);
                  setVersion('');
                },
                async () => {
                  const result = await request<SyncResult>('/sync', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(query()),
                  });
                  setBatch(result);
                  setStatus(await request<Status>('/status'));
                },
              )
            }
          >
            更新入库
          </Button>
          <Button
            disabled={busy}
            onClick={() =>
              run(
                () => {
                  setVersions([]);
                  setVersionsLoaded(false);
                  setVersion('');
                  setBars(undefined);
                },
                async () => {
                  const v = query();
                  setVersions(
                    await request<Version[]>(
                      `/versions?${params({ symbol: v.symbol, frequency: v.frequency, source: v.source })}`,
                    ),
                  );
                  setVersionsLoaded(true);
                },
              )
            }
          >
            查询版本
          </Button>
          <select
            disabled={busy}
            aria-label="版本"
            value={version}
            onChange={(e) => {
              setVersion(e.target.value);
              setBars(undefined);
            }}
          >
            <option value="">最新入库版本</option>
            {versions.map((v) => (
              <option key={v.version} value={String(v.version)}>
                版本 {v.version} · {v.start} 至 {v.end} · {v.count} 条
              </option>
            ))}
          </select>
          <Button disabled={busy} onClick={() => preview(true)}>
            回看入库版本
          </Button>
        </div>
        {batch && (
          <div className="hub-result">
            <Scope q={q} />
            <p>
              最近批次：新增 {batch.inserted} 条，修正 {batch.corrected} 条，未变化{' '}
              {batch.unchanged} 条
            </p>
            <p>
              入库覆盖 {batch.start} 至 {batch.end} · 版本 {batch.version} · 指纹{' '}
              <span className="hub-fingerprint">{batch.fingerprint}</span> · 更新时间{' '}
              {beijingTime(batch.updated_at)}
            </p>
          </div>
        )}
        {versionsLoaded && (
          <div className="hub-result">
            <Scope q={q} />
            <p>已查询到 {versions.length} 个版本：</p>
            {versions.map((v) => (
              <p key={v.version}>
                版本 {v.version} · {v.start} 至 {v.end} · {v.count} 条 · 指纹{' '}
                <span className="hub-fingerprint">{v.fingerprint}</span> ·{' '}
                {beijingTime(v.updated_at)}
              </p>
            ))}
          </div>
        )}
        {bars && (
          <div className="hub-result">
            <Scope q={q} />
            <p>
              共 {bars.count} 条
              {bars.version != null
                ? ` · 入库版本 ${bars.version}`
                : barsStored
                  ? ' · 入库数据'
                  : ' · 原始数据'}
            </p>
            <Notes items={bars.notes} />
            <Rows rows={(bars.rows ?? []).slice(page * 10, page * 10 + 10)} />
            <div className="hub-actions">
              <Button disabled={busy || page === 0} onClick={() => setPage(page - 1)}>
                上一页
              </Button>
              <span>第 {page + 1} 页</span>
              <Button
                disabled={busy || (page + 1) * 10 >= (bars.rows?.length ?? 0)}
                onClick={() => setPage(page + 1)}
              >
                下一页
              </Button>
            </div>
          </div>
        )}
      </Card>
      <Card className="hub-section" title="在线与离线差异" size="small">
        <p className="hub-muted">仅对照日线，最多 31 天（含起止日）。</p>
        <Button
          disabled={busy}
          onClick={() =>
            run(
              () => setComparison(undefined),
              async () => {
                const v = period(31);
                setComparison(
                  await request<Result>(
                    `/compare?${params({ symbol: v.symbol, start: v.start, end: v.end })}`,
                  ),
                );
              },
            )
          }
        >
          对照行情
        </Button>
        {comparison && (
          <div className="hub-result">
            <p className="hub-scope">
              {q.symbol.trim().toUpperCase()} · 日线 · {q.start} 至 {q.end}
            </p>
            <p>匹配 {comparison.matched} 条</p>
            <Notes items={[...(comparison.issues ?? []), ...(comparison.notes ?? [])]} />
            <Rows rows={comparison.differences ?? []} />
          </div>
        )}
      </Card>
      <Card className="hub-section" title="已入库数据" size="small">
        <p className="hub-muted">
          选择一项填入查询条件，再查询版本或回看；未入库的标的也可直接输入。
        </p>
        {status?.catalog?.length ? (
          <div className={`hub-catalog${status.catalog.length > 5 ? ' hub-catalog-scroll' : ''}`}>
            {status.catalog.map((v, i) => (
              <button
                type="button"
                disabled={busy}
                className="hub-catalog-item"
                key={`${v.symbol}-${v.source}-${v.frequency}-${v.version}-${i}`}
                onClick={() => selectCatalog(v)}
              >
                <strong>{v.symbol}</strong>
                <span>
                  {label(sourceLabels, v.source, '未知来源')} ·{' '}
                  {label(frequencyLabels, v.frequency, '未知频率')}
                </span>
                <span>
                  {v.start} 至 {v.end} · {v.count} 条
                </span>
                <span title={`完整指纹：${v.fingerprint}`}>
                  版本 {v.version} · 指纹 {v.fingerprint.slice(0, 8)}…
                </span>
                <span>更新于 {beijingTime(v.updated_at)}</span>
              </button>
            ))}
          </div>
        ) : (
          <p className="hub-muted">{status ? '暂无已入库数据' : '目录未取得'}</p>
        )}
      </Card>
      <Card className="hub-section" title="历史资料" size="small">
        <fieldset className="hub-fieldset" disabled={busy}>
          <div className="hub-fields">
            <label>
              截至日期
              <input
                type="date"
                value={asOf}
                onChange={(e) => {
                  setHistory(undefined);
                  setAsOf(e.target.value);
                }}
              />
            </label>
            <label>
              类型
              <select
                value={kind}
                onChange={(e) => {
                  setHistory(undefined);
                  setKind(e.target.value);
                }}
              >
                <option value="index">历史成分</option>
                <option value="st">历史 ST</option>
                <option value="finance">历史财报</option>
              </select>
            </label>
            {kind === 'finance' && (
              <label>
                财务表
                <select
                  value={table}
                  onChange={(e) => {
                    setHistory(undefined);
                    setTable(e.target.value);
                  }}
                >
                  <option value="7001">资产负债</option>
                  <option value="7002">利润</option>
                  <option value="7003">现金流</option>
                  <option value="7004">股本</option>
                  <option value="7008">财务指标</option>
                </select>
              </label>
            )}
          </div>
        </fieldset>
        <div className="hub-actions">
          <Button
            disabled={busy}
            onClick={() =>
              run(
                () => setHistory(undefined),
                async () => {
                  if (!q.symbol.trim() || !asOf) throw new Error('请输入代码和截至日期');
                  setHistory(
                    await request<Result>(
                      `/history?${params({ symbol: q.symbol.trim().toUpperCase(), as_of: asOf, kind, table })}`,
                    ),
                  );
                },
              )
            }
          >
            查询历史资料
          </Button>
        </div>
        {history && (
          <div className="hub-result">
            <p className="hub-scope">
              {q.symbol.trim().toUpperCase()} · 截至 {asOf}
            </p>
            <p>{history.summary}</p>
            <Rows rows={history.rows ?? []} />
            <Notes items={history.notes} />
          </div>
        )}
      </Card>
      <Card className="hub-section" title="题目所需数据检查" size="small">
        <p className="hub-muted">
          沪深日线可手动同步当前标的和区间的交易日历与权益事件；点击后会访问大 QMT
          只读服务并保存本地快照。
        </p>
        <div className="hub-actions">
          <Button
            disabled={busy}
            onClick={() =>
              run(
                () => {
                  setReference(undefined);
                  setCheck(undefined);
                },
                async () => setReference(await syncReference(period(Infinity))),
              )
            }
          >
            同步日历与权益
          </Button>
        </div>
        {reference && (
          <div className="hub-result">
            <p className="hub-scope">
              {reference.symbol} · 观察区间 {reference.start} 至 {reference.end}
            </p>
            <p>
              交易日 {reference.sessions} 天 · 权益事件 {reference.actions} 条
            </p>
            <details>
              <summary>查看快照指纹</summary>
              <p className="hub-fingerprint">交易日历：{reference.calendar}</p>
              <p className="hub-fingerprint">权益事件：{reference.events}</p>
            </details>
          </div>
        )}
        <Checkbox.Group
          disabled={busy}
          options={Object.entries(needLabels).map(([value, label]) => ({ label, value }))}
          value={needs}
          onChange={(v) => {
            setCheck(undefined);
            setNeeds(v as string[]);
          }}
        />
        <div className="hub-actions">
          <Button
            disabled={busy}
            onClick={() =>
              run(
                () => setCheck(undefined),
                async () => {
                  const v = period(Infinity);
                  if (!needs.length) throw new Error('请至少选择一项需求');
                  setCheck(
                    await request<Result>(
                      `/check?${params({ symbol: v.symbol, start: v.start, end: v.end, needs: needs.join(',') })}`,
                    ),
                  );
                },
              )
            }
          >
            检查需求
          </Button>
        </div>
        {check && (
          <div className="hub-result">
            <p className="hub-scope">
              {q.symbol.trim().toUpperCase()} · {q.start} 至 {q.end}
            </p>
            <p>{check.summary}</p>
            {check.items?.map((x, i) => (
              <p key={i}>
                {label(needLabels, x.name, x.name)}：{label(stateLabels, x.state)} — {x.detail}
              </p>
            ))}
          </div>
        )}
      </Card>
    </section>
  );
}
