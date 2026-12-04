import { useEffect, useState } from 'react';
import { Alert, AutoComplete, Button, Input, InputNumber, Select } from 'antd';
import {
  AppstoreOutlined,
  ExperimentOutlined,
  LineChartOutlined,
  DatabaseOutlined,
  FileTextOutlined,
  SettingOutlined,
  PlayCircleFilled,
  ArrowLeftOutlined,
} from '@ant-design/icons';
import './pattern.css';
import ResearchProgress, { draftProgress, PhaseIcon, Progress } from './ResearchProgress';

type Round = {
  number: number;
  hypothesis: string;
  status: string;
  run_id?: string;
  objective?: number;
  metrics?: Record<string, number>;
  direction: Record<string, string>;
  model_call?: { session_id: string };
  prediction?: {
    cache_hit: boolean;
    folds?: unknown[];
    config?: { features?: string[]; model?: string };
  };
};
type Session = {
  progress?: Progress;
  id: string;
  status: string;
  stage: string;
  error?: string;
  elapsed_seconds: number;
  config: Record<string, unknown>;
  rounds: Round[];
  logs: { time: string; stage: string; message: string }[];
  seed_bars?: number;
  matches?: Record<string, unknown[]>;
  scan?: { security: string; score: number; action: string }[];
  conclusion?: string;
  validation?: Record<string, { run_id: string; metrics: Record<string, number> }>;
};
type Candle = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};
type View = {
  candles: Candle[];
  equity: { date: string; strategy: number; benchmark: number }[];
  feature_importance: { name: string; value: number }[];
  security_names?: Record<string, string>;
  samples: { security: string; name?: string; realized_return: number; close: number[] }[];
};
const empty: View = { candles: [], equity: [], feature_importance: [], samples: [] };
async function api<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch('/api/v2/pattern-research' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const v = await r.json();
  if (!r.ok) throw Error(typeof v.detail === 'string' ? v.detail : JSON.stringify(v.detail));
  return v;
}
const pct = (v?: number) => (v === undefined ? '—' : (v * 100).toFixed(2) + '%');
const statusLabels: Record<string, string> = {
  DRAFT: '待开始',
  RUNNING: '正在研究',
  SUCCEEDED: '研究完成',
  FAILED: '研究失败',
  STOPPED: '已停止',
  INTERRUPTED: '已中断',
  PAUSED_MODEL: '模型暂停',
};

function Line({
  values,
  color = '#ff434b',
  width = 500,
  height = 140,
}: {
  values: number[];
  color?: string;
  width?: number;
  height?: number;
}) {
  if (values.length < 2) return <div className="pr-empty">等待真实结果</div>;
  const lo = Math.min(...values),
    hi = Math.max(...values),
    span = hi - lo || 1;
  return (
    <svg role="img" aria-label="真实价格走势" viewBox={`0 0 ${width} ${height}`}>
      <polyline
        fill="none"
        stroke={color}
        strokeWidth="2"
        points={values
          .map(
            (v, i) =>
              `${(i / (values.length - 1)) * (width - 4) + 2},${height - 5 - ((v - lo) / span) * (height - 10)}`,
          )
          .join(' ')}
      />
    </svg>
  );
}

function Candles({
  rows,
  start,
  end,
  onSelect,
}: {
  rows: Candle[];
  start: string;
  end: string;
  onSelect?: (a: string, b: string) => void;
}) {
  const [anchor, setAnchor] = useState<number | null>(null);
  const indexAt = (e: React.PointerEvent<SVGSVGElement>) =>
    Math.max(
      0,
      Math.min(
        rows.length - 1,
        Math.round(
          ((((e.clientX - e.currentTarget.getBoundingClientRect().left) /
            e.currentTarget.getBoundingClientRect().width) *
            720 -
            12) /
            650) *
            (rows.length - 1),
        ),
      ),
    );
  if (!rows.length)
    return (
      <div className="pr-chart-empty">选择股票和显示年份即可预览行情；拖动K线设置目标区间</div>
    );
  const max = Math.max(...rows.map((r) => r.high)),
    min = Math.min(...rows.map((r) => r.low)),
    vol = Math.max(...rows.map((r) => r.volume));
  const x = (i: number) => 12 + (i / (rows.length - 1)) * 650,
    y = (v: number) => 180 - ((v - min) / (max - min || 1)) * 160;
  const first = rows.findIndex((r) => r.date >= start),
    last = rows.length - 1 - [...rows].reverse().findIndex((r) => r.date <= end);
  return (
    <svg
      className="pr-candles"
      onPointerDown={(e) => {
        if (!onSelect) return;
        const i = indexAt(e);
        setAnchor(i);
        e.currentTarget.setPointerCapture(e.pointerId);
        onSelect(rows[i].date, rows[i].date);
      }}
      onPointerMove={(e) => {
        if (anchor === null || !onSelect) return;
        const i = indexAt(e);
        onSelect(rows[Math.min(anchor, i)].date, rows[Math.max(anchor, i)].date);
      }}
      onPointerUp={() => setAnchor(null)}
      role="img"
      aria-label="目标区间真实K线与成交量"
      viewBox="0 0 720 260"
    >
      {[0, 1, 2, 3, 4].map((i) => (
        <g key={i}>
          <line x1="10" x2="665" y1={20 + i * 40} y2={20 + i * 40} stroke="#edf1f5" />
          <text x="675" y={24 + i * 40} fill="#7d899e" fontSize="11">
            {(max - (i * (max - min)) / 4).toFixed(1)}
          </text>
        </g>
      ))}
      {first >= 0 && last >= first && (
        <g>
          <rect
            x={x(first)}
            y="15"
            width={Math.max(2, x(last) - x(first))}
            height="175"
            fill="#246bff"
            opacity=".09"
          />
          {[first, last].map((i) => (
            <line key={i} x1={x(i)} x2={x(i)} y1="15" y2="190" stroke="#226bff" />
          ))}
        </g>
      )}
      {rows.map((r, i) => {
        const color = r.close >= r.open ? '#ff4f5e' : '#16b382';
        return (
          <g key={r.date}>
            <title>
              {r.date} 开{r.open.toFixed(2)} 收{r.close.toFixed(2)}
            </title>
            <line x1={x(i)} x2={x(i)} y1={y(r.high)} y2={y(r.low)} stroke={color} />
            <rect
              x={x(i) - 1}
              y={Math.min(y(r.open), y(r.close))}
              width="2"
              height={Math.max(1, Math.abs(y(r.open) - y(r.close)))}
              fill={color}
            />
            <rect
              x={x(i) - 1}
              y={237 - (r.volume / (vol || 1)) * 35}
              width="2"
              height={(r.volume / (vol || 1)) * 35}
              fill={color}
            />
          </g>
        );
      })}
      {[0, 0.25, 0.5, 0.75, 1].map((t) => (
        <text
          key={t}
          x={12 + t * 650}
          y="255"
          textAnchor={t === 1 ? 'end' : 'start'}
          fill="#7d899e"
          fontSize="11"
        >
          {rows[Math.round(t * (rows.length - 1))].date.slice(0, 7)}
        </text>
      ))}
    </svg>
  );
}

export default function PatternResearch({ onExit }: { onExit: (page?: string) => void }) {
  const [sessions, setSessions] = useState<Session[]>([]),
    [session, setSession] = useState<Session | null>(null),
    [view, setView] = useState<View>(empty),
    [tab, setTab] = useState('研究结果'),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false);
  const [securityText, setSecurityText] = useState('600519.XSHG'),
    [securityQuery, setSecurityQuery] = useState(''),
    [securityOptions, setSecurityOptions] = useState<{ security: string; name: string }[]>([]),
    [previewLoading, setPreviewLoading] = useState(false),
    [previewError, setPreviewError] = useState('');
  const [devStart, setDevStart] = useState('2021-01-01'),
    [devEnd, setDevEnd] = useState('2023-12-29'),
    [sealedStart, setSealedStart] = useState('2024-01-01'),
    [dataEnd, setDataEnd] = useState('2026-10-16');
  const [security, setSecurity] = useState('600519.XSHG'),
    [start, setStart] = useState('2020-03-20'),
    [end, setEnd] = useState('2020-07-15'),
    [rounds, setRounds] = useState(2),
    [horizon, setHorizon] = useState(60),
    [target, setTarget] = useState(15),
    [description, setDescription] = useState(
      '从指定上涨区间研究前期量价特征，比较真实滚动模型和退出规则，在其他证券与后续时期验证。',
    ),
    [advanced, setAdvanced] = useState(false);
  async function action(fn: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    api<Session[]>('')
      .then((items) => {
        setSessions(items);
      })
      .catch((e) => setError(e.message));
  }, []);
  useEffect(() => {
    if (!session) return;
    const id = session.id;
    let cancelled = false,
      flight = false;
    const poll = async () => {
      if (flight) return;
      flight = true;
      try {
        const s = await api<Session>('/' + id);
        if (!cancelled) setSession(s);
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        flight = false;
      }
    };
    const timer = setInterval(poll, 3000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [session?.id]);
  useEffect(() => {
    if (!session) return;
    let cancelled = false;
    api<View>('/' + session.id + '/view')
      .then((v) => {
        if (!cancelled) setView(v);
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [session?.id, session?.stage, session?.rounds.filter((r) => r.metrics).length]);
  useEffect(() => {
    let cancelled = false;
    const timer = setTimeout(
      () => {
        api<{ security: string; name: string }[]>(
          '/securities?q=' + encodeURIComponent(securityQuery),
        )
          .then((options) => {
            if (!cancelled) setSecurityOptions(options);
          })
          .catch(() => {});
      },
      securityQuery ? 350 : 0,
    );
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [securityQuery]);
  useEffect(() => {
    if (session) return;
    const controller = new AbortController();
    const year = start.slice(0, 4);
    setPreviewLoading(true);
    setPreviewError('');
    setView(empty);
    fetch(
      '/api/v2/data/offline-preview?security=' +
        encodeURIComponent(security) +
        '&start=' +
        year +
        '-01-01&end=' +
        year +
        '-12-31',
      { signal: controller.signal },
    )
      .then(async (r) => {
        const data = await r.json();
        if (!r.ok)
          throw Error(typeof data.detail === 'string' ? data.detail : '本地行情预览不可用');
        if (!controller.signal.aborted) {
          setView((v) => ({ ...v, candles: data.records }));
          if (!data.records.length)
            setPreviewError('该股票在显示年份没有本地行情，请选择其他年份或股票。');
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setPreviewError(e.message);
      })
      .finally(() => {
        if (!controller.signal.aborted) setPreviewLoading(false);
      });
    return () => controller.abort();
  }, [session?.id, security, start.slice(0, 4)]);
  function newDraft(from?: Session) {
    const c = from?.config;
    setSession(null);
    setView(empty);
    setTab('研究结果');
    setError('');
    requestAnimationFrame(() =>
      document.querySelector('.pr-shell')?.scrollTo({ top: 0, behavior: 'auto' }),
    );
    if (c) {
      setSecurity(String(c.seed_security));
      setSecurityText(String(c.seed_security));
      setStart(String(c.seed_start));
      setEnd(String(c.seed_end));
      setRounds(Number(c.rounds));
      setHorizon(Number(c.horizon));
      setTarget(Number(c.target_return) * 100);
      setDescription(String(c.purpose ?? description));
      setDevStart(String(c.development_start));
      setDevEnd(String(c.development_end));
      setSealedStart(String(c.sealed_start));
      setDataEnd(String(c.data_end));
    }
  }
  const timelineError =
    !session &&
    (start >= end
      ? '目标区间至少需要两个不同日期。'
      : end >= devStart
        ? '目标区间必须早于开发开始，请调整下方研究划分。'
        : devStart >= devEnd || devEnd >= sealedStart || sealedStart > dataEnd
          ? '开发与封存日期顺序不正确，请调整研究划分。'
          : '');
  function suggestTimeline() {
    const from = new Date(end + 'T00:00:00Z');
    from.setUTCDate(from.getUTCDate() + 1);
    const until = new Date(dataEnd + 'T00:00:00Z');
    const days = Math.floor((until.getTime() - from.getTime()) / 86400000);
    if (days < 180) {
      setError('目标区间之后不足约半年历史，无法同时安排开发与封存验证。请选择更早的目标区间。');
      return;
    }
    const split = new Date(from.getTime() + Math.floor(days * 0.65) * 86400000);
    const sealed = new Date(split.getTime() + 86400000);
    setDevStart(from.toISOString().slice(0, 10));
    setDevEnd(split.toISOString().slice(0, 10));
    setSealedStart(sealed.toISOString().slice(0, 10));
    setAdvanced(true);
    setError('');
  }
  const completed = session?.rounds.filter((r) => r.metrics) ?? [];
  const eligible = completed.filter(
    (r) => (r.metrics?.closed_trades ?? 0) >= 10 && (r.metrics?.max_drawdown ?? 1) <= 0.3,
  );
  const best = (eligible.length ? eligible : completed).sort(
    (a, b) => (b.objective ?? 0) - (a.objective ?? 0),
  )[0];
  const progress = session?.progress ?? draftProgress;
  const actualSecurity = String(session?.config.seed_security ?? security);
  const securityName =
    view.security_names?.[actualSecurity] ??
    securityOptions.find((o) => o.security === actualSecurity)?.name;
  const securityPending = !session && securityText.trim().toUpperCase() !== security;
  const actualStart = String(session?.config.seed_start ?? start),
    actualEnd = String(session?.config.seed_end ?? end);
  return (
    <div className="pr-shell">
      <aside className="pr-sidebar">
        <a className="pr-brand" onClick={() => onExit()}>
          <span>↗</span>QuantRadar2
        </a>
        <nav>
          {[
            [AppstoreOutlined, '工作台'],
            [LineChartOutlined, '回测管理'],
            [ExperimentOutlined, '自动研究'],
            [AppstoreOutlined, '策略库'],
            [DatabaseOutlined, '行情数据'],
            [LineChartOutlined, '模型与特征'],
            [FileTextOutlined, '研究记录'],
            [SettingOutlined, '系统设置'],
          ].map(([Icon, label]) => {
            const I = Icon as typeof AppstoreOutlined;
            return (
              <button
                key={String(label)}
                className={label === '自动研究' ? 'active' : ''}
                onClick={() => {
                  if (label === '研究记录') document.getElementById('pr-history')?.scrollIntoView();
                  else if (label === '模型与特征') setTab('特征分析');
                  else if (label === '系统设置') setAdvanced(true);
                  else if (label !== '自动研究')
                    onExit(
                      label === '行情数据'
                        ? 'data'
                        : label === '回测管理'
                          ? 'records'
                          : label === '工作台'
                            ? 'workbench'
                            : 'strategies',
                    );
                }}
              >
                <I />
                {String(label)}
              </button>
            );
          })}
        </nav>
        <div className="pr-side-status">
          <span className="pr-dot" />
          BulletTrade · 研究回测<p>行情来源：现有只读数据服务</p>
          <small>本地研究 · v2</small>
        </div>
      </aside>
      <main className="pr-main">
        <header className="pr-top">
          <span>自动研究　›　{session ? '研究详情' : '新建研究'}</span>
          <div>
            源码复用研究　 /　 本地工作区　　<span className="pr-avatar">研</span>
          </div>
        </header>
        <div className="pr-title">
          <div>
            <h1>
              基于K线形态的自动研究 <span>ⓘ</span>
            </h1>
            <p>
              输入一段K线形态，系统自动寻找历史样本、提取量价特征、滚动训练与回测验证，形成可追溯的候选策略。
            </p>
          </div>
          <Button
            icon={<FileTextOutlined />}
            onClick={() => document.getElementById('pr-history')?.scrollIntoView()}
          >
            研究记录
          </Button>
        </div>
        <ResearchProgress progress={progress} />
        <div className="pr-session-toolbar">
          <div>
            <strong>{session ? '查看已冻结的研究会话' : '新建研究'}</strong>
            <span>
              {session
                ? session.id.slice(0, 8) + ' · ' + (statusLabels[session.status] ?? session.status)
                : '先选择股票和行情区间，再开始自动研究'}
            </span>
          </div>
          <div>
            <Select
              aria-label="研究历史"
              placeholder="查看历史研究"
              style={{ width: 260 }}
              value={session?.id}
              options={sessions.map((s) => ({
                value: s.id,
                label:
                  String(s.config.seed_security) +
                  ' · ' +
                  (statusLabels[s.status] ?? s.status) +
                  ' · ' +
                  s.id.slice(0, 8),
              }))}
              onChange={(id) =>
                action(async () => {
                  setView(empty);
                  setSession(await api<Session>('/' + id));
                })
              }
            />
            {session && (
              <Button type="primary" onClick={() => newDraft(session)}>
                以此目标新建研究
              </Button>
            )}
          </div>
        </div>
        {session && (
          <Alert
            type="info"
            showIcon
            message="当前为历史会话，证券和研究参数已冻结。点击“以此目标新建研究”即可修改股票与区间，不会改变原实验。"
          />
        )}
        {error && <Alert type="error" message={error} closable onClose={() => setError('')} />}
        <div className="pr-upper">
          <section className="pr-card pr-settings">
            <h3>研究目标设置</h3>
            <div className="pr-tabs">
              <strong className="pr-input-mode">基于K线形态</strong>
              <span>选择真实股票与结果区间作为研究目标</span>
            </div>
            <div className="pr-setting-grid">
              <div>
                <div className="pr-chart-controls">
                  <span>选择一段上涨的K线形态</span>
                  <Select value="日线" options={[{ value: '日线' }]} style={{ width: 75 }} />
                  <AutoComplete
                    aria-label="目标证券"
                    style={{ width: 225 }}
                    value={session ? actualSecurity : securityText}
                    disabled={!!session}
                    options={securityOptions.map((o) => ({
                      value: o.security,
                      label: o.name + ' · ' + o.security,
                    }))}
                    placeholder="输入股票名称或代码"
                    onSearch={setSecurityQuery}
                    onChange={setSecurityText}
                    onSelect={(value) => {
                      setSecurity(value);
                      setSecurityText(value);
                    }}
                    onBlur={() => {
                      const text = securityText.trim().toUpperCase();
                      if (/^\d{6}(\.(XSHG|XSHE))?$/.test(text)) {
                        const code = text.includes('.')
                          ? text
                          : text + (/^[569]/.test(text) ? '.XSHG' : '.XSHE');
                        setSecurity(code);
                        setSecurityText(code);
                      }
                    }}
                  />
                  <span className="pr-selected-security">
                    {securityPending
                      ? '请选择股票或确认代码'
                      : (securityName ?? '输入代码可直接预览')}
                  </span>
                  <input
                    aria-label="区间开始"
                    type="date"
                    value={actualStart}
                    disabled={!!session}
                    onChange={(e) => setStart(e.target.value)}
                  />
                  <span>～</span>
                  <input
                    aria-label="区间结束"
                    type="date"
                    value={actualEnd}
                    disabled={!!session}
                    onChange={(e) => setEnd(e.target.value)}
                  />
                </div>
                {!session && (
                  <div className="pr-preview-help">
                    <span>图表显示</span>
                    <Select
                      aria-label="行情显示年份"
                      size="small"
                      value={start.slice(0, 4)}
                      options={Array.from({ length: new Date().getFullYear() - 1999 }, (_, i) => ({
                        value: String(2000 + i),
                        label: String(2000 + i) + '年',
                      }))}
                      onChange={(year) => {
                        setStart(year + '-01-01');
                        setEnd(year + '-12-31');
                      }}
                    />
                    <span>拖动K线选择区间，或填写起止日期</span>
                  </div>
                )}
                {!session && previewError && <Alert type="warning" message={previewError} />}
                <div className={previewLoading ? 'pr-preview-loading' : ''}>
                  <Candles
                    rows={view.candles}
                    start={actualStart}
                    end={actualEnd}
                    onSelect={
                      session
                        ? undefined
                        : (a, b) => {
                            setStart(a);
                            setEnd(b);
                          }
                    }
                  />
                </div>
                <h4>研究目标描述</h4>
                <Input.TextArea
                  rows={4}
                  maxLength={500}
                  showCount
                  value={String(session?.config.purpose ?? description)}
                  disabled={!!session}
                  onChange={(e) => setDescription(e.target.value)}
                />
              </div>
              <div className="pr-parameters">
                <h4>目标区间信息</h4>
                <dl>
                  <dt>起始日期</dt>
                  <dd>{actualStart}</dd>
                  <dt>结束日期</dt>
                  <dd>{actualEnd}</dd>
                  <dt>区间长度</dt>
                  <dd>
                    {session?.seed_bars ??
                      (view.candles.length
                        ? view.candles.filter((r) => r.date >= start && r.date <= end).length
                        : '—')}{' '}
                    个交易日
                  </dd>
                  <dt>相似事件</dt>
                  <dd>
                    {session?.matches
                      ? Object.values(session.matches).reduce((a, b) => a + b.length, 0)
                      : '—'}
                  </dd>
                  <dt>数据口径</dt>
                  <dd>{session ? '会话固定 / 前复权' : '本地原价预览'}</dd>
                </dl>
                <h4>研究参数</h4>
                <label>
                  自动迭代轮数
                  <InputNumber
                    min={2}
                    max={6}
                    value={Number(session?.config.rounds ?? rounds)}
                    disabled={!!session}
                    onChange={(v) => v && setRounds(v)}
                  />
                </label>
                <label>
                  标签结果窗口
                  <InputNumber
                    min={2}
                    max={252}
                    value={Number(session?.config.horizon ?? horizon)}
                    disabled={!!session}
                    onChange={(v) => v && setHorizon(v)}
                  />
                </label>
                <label>
                  目标区间涨幅
                  <InputNumber
                    min={1}
                    max={100}
                    addonAfter="%"
                    value={session ? Number(session.config.target_return) * 100 : target}
                    disabled={!!session}
                    onChange={(v) => v && setTarget(v)}
                  />
                </label>
                <label>
                  研究范围
                  <span>
                    {Array.isArray(session?.config.securities)
                      ? session.config.securities.length
                      : new Set([
                          security,
                          '600519.XSHG',
                          '000001.XSHE',
                          '600036.XSHG',
                          '000333.XSHE',
                          '601318.XSHG',
                          '600900.XSHG',
                        ]).size}
                    只固定股票
                  </span>
                </label>
                <p className="pr-note">
                  开发 {String(session?.config.development_start ?? devStart)} ～{' '}
                  {String(session?.config.development_end ?? devEnd)}
                  <br />
                  封存 {String(session?.config.sealed_start ?? sealedStart)} ～{' '}
                  {String(session?.config.data_end ?? dataEnd)}
                </p>
                {timelineError && (
                  <Alert
                    type="warning"
                    message={timelineError}
                    action={
                      <Button size="small" onClick={suggestTimeline}>
                        自动匹配研究区间
                      </Button>
                    }
                  />
                )}
                <button className="pr-advanced" onClick={() => setAdvanced(!advanced)}>
                  ⌄ 高级选项
                </button>
                {advanced && (
                  <div>
                    <label>
                      开发开始
                      <input
                        aria-label="开发开始"
                        type="date"
                        value={String(session?.config.development_start ?? devStart)}
                        disabled={!!session}
                        onChange={(e) => setDevStart(e.target.value)}
                      />
                    </label>
                    <label>
                      开发结束
                      <input
                        aria-label="开发结束"
                        type="date"
                        value={String(session?.config.development_end ?? devEnd)}
                        disabled={!!session}
                        onChange={(e) => setDevEnd(e.target.value)}
                      />
                    </label>
                    <label>
                      封存开始
                      <input
                        aria-label="封存开始"
                        type="date"
                        value={String(session?.config.sealed_start ?? sealedStart)}
                        disabled={!!session}
                        onChange={(e) => setSealedStart(e.target.value)}
                      />
                    </label>
                    <label>
                      数据截止
                      <input
                        aria-label="数据截止"
                        type="date"
                        value={String(session?.config.data_end ?? dataEnd)}
                        disabled={!!session}
                        onChange={(e) => setDataEnd(e.target.value)}
                      />
                    </label>
                    <p className="pr-note">
                      目标区间须早于开发开始，开发结束须早于封存开始。标签和评价标准在启动时冻结；历史目标不能直接作为当时的入场信号。
                    </p>
                  </div>
                )}
                {!session ? (
                  <Button
                    type="primary"
                    block
                    size="large"
                    icon={<PlayCircleFilled />}
                    loading={busy}
                    disabled={
                      securityPending ||
                      !!timelineError ||
                      previewLoading ||
                      !!previewError ||
                      !view.candles.length ||
                      view.candles.filter((r) => r.date >= start && r.date <= end).length < 3
                    }
                    onClick={() =>
                      action(async () => {
                        const s = await api<Session>('', {
                          config: {
                            seed_security: security,
                            seed_start: start,
                            seed_end: end,
                            rounds,
                            horizon,
                            target_return: target / 100,
                            purpose: description,
                            data_start:
                              String(Math.min(2014, Number(start.slice(0, 4)) - 3)) + '-01-01',
                            development_start: devStart,
                            development_end: devEnd,
                            sealed_start: sealedStart,
                            data_end: dataEnd,
                          },
                          submission_key: crypto.randomUUID(),
                        });
                        setSession(s);
                        setView(empty);
                        const running = await api<Session>('/' + s.id + '/start', {});
                        setSession(running);
                        setSessions((items) => [running, ...items]);
                      })
                    }
                  >
                    开始自动研究
                  </Button>
                ) : (
                  <Button
                    block
                    type="primary"
                    disabled={session.status === 'RUNNING' || session.status === 'SUCCEEDED'}
                    loading={busy}
                    onClick={() =>
                      action(async () =>
                        setSession(await api<Session>('/' + session.id + '/start', {})),
                      )
                    }
                  >
                    {session.status === 'DRAFT'
                      ? '开始自动研究'
                      : session.status === 'SUCCEEDED'
                        ? '研究已完成'
                        : '恢复研究'}
                  </Button>
                )}
              </div>
            </div>
          </section>
          <section className="pr-card pr-progress">
            <div className="pr-card-heading">
              <h3>研究执行进度</h3>
              {session?.status === 'RUNNING' && (
                <Button
                  danger
                  size="small"
                  onClick={() =>
                    action(async () =>
                      setSession(await api<Session>('/' + session.id + '/stop', {})),
                    )
                  }
                >
                  停止研究
                </Button>
              )}
            </div>
            <p>
              <span className="pr-dot" />
              {session
                ? (statusLabels[session.status] ?? session.status) +
                  ' · 第' +
                  progress.iteration +
                  ' / ' +
                  progress.iterations +
                  '轮'
                : '尚未开始'}
            </p>
            <p className="pr-progress-detail">{progress.detail}</p>
            <div className="pr-progress-list">
              {progress.steps.map((phase, i) => (
                <div
                  key={phase.key}
                  className={'pr-phase-row ' + phase.state}
                  data-state={phase.state}
                >
                  <b>
                    <PhaseIcon phase={phase} index={i} />
                  </b>
                  <strong>
                    {i + 1}. {phase.label}
                  </strong>
                  <span>
                    {phase.state === 'complete'
                      ? '已完成'
                      : phase.state === 'running'
                        ? '正在执行'
                        : phase.state === 'failed'
                          ? '执行失败'
                          : phase.state === 'paused'
                            ? '已暂停'
                            : '等待执行'}
                  </span>
                </div>
              ))}
            </div>
            <p className="pr-note">
              每轮假设与特征 → 滚动训练 → 回测反馈会重复；所有对照和封存验证结束后才进入扫描与导出。
            </p>
            <div className="pr-log">
              <h4>
                实时日志 <span>真实会话事件</span>
              </h4>
              {session?.logs.length ? (
                session.logs.slice(-8).map((l, i) => (
                  <div key={i}>
                    <time>{new Date(l.time).toLocaleTimeString('zh-CN', { hour12: false })}</time>
                    <b>[{l.stage}]</b>
                    <span>{l.message}</span>
                  </div>
                ))
              ) : (
                <p>启动后记录数据、模型调用、trial、回测与反馈。</p>
              )}
            </div>
            {session?.error && <Alert type="error" message={session.error} />}
          </section>
        </div>
        <section className="pr-card pr-results">
          <div className="pr-tabs">
            {[
              '研究结果',
              '相似形态',
              '特征分析',
              '模型表现',
              '策略回测',
              '候选股票',
              '研究报告',
            ].map((t) => (
              <button key={t} className={tab === t ? 'active' : ''} onClick={() => setTab(t)}>
                {t}
              </button>
            ))}
          </div>
          {tab === '研究结果' ? (
            <div className="pr-result-grid">
              <div>
                <h3>
                  最佳策略表现 <small>开发区间 / 扣成本</small>
                </h3>
                <div className="pr-metrics">
                  {[
                    ['年化收益', pct(best?.metrics?.annual_return)],
                    ['夏普比率', best?.metrics?.sharpe?.toFixed(2) ?? '—'],
                    ['最大回撤', pct(best?.metrics?.max_drawdown)],
                    ['真实账户', best ? '已关联' : '—'],
                  ].map(([k, v]) => (
                    <div key={k}>
                      <span>{k}</span>
                      <b>{v}</b>
                    </div>
                  ))}
                </div>
                {view.equity.length ? (
                  <>
                    <div className="pr-legend">
                      ● 策略收益　<span>● 基准收益</span>
                    </div>
                    <Equity rows={view.equity} />
                  </>
                ) : (
                  <div className="pr-empty">真实回测完成后显示净值曲线</div>
                )}
              </div>
              <div>
                <h3>
                  相似形态案例 <small>结果匹配，不是买点</small>
                </h3>
                <div className="pr-sample-grid">
                  {view.samples.slice(0, 4).map((s) => (
                    <div key={s.security}>
                      <strong className="pr-security-name">
                        {s.name ?? '名称待补充'}
                        <small>{s.security}</small>
                      </strong>
                      <em>{pct(s.realized_return)}</em>
                      <Line values={s.close} height={95} />
                    </div>
                  ))}
                  {!view.samples.length && <div className="pr-empty">等待STUMPY检索结果</div>}
                </div>
              </div>
              <div>
                <h3>
                  核心特征重要性 <small>模型依赖，非因果</small>
                </h3>
                {view.feature_importance.length ? (
                  view.feature_importance.map((f) => (
                    <div className="pr-feature" key={f.name}>
                      <span>{f.name}</span>
                      <i style={{ width: Math.max(1, f.value * 100) + '%' }} />
                      <small>{f.value.toFixed(3)}</small>
                    </div>
                  ))
                ) : (
                  <div className="pr-empty">尚无可展示的树模型重要性</div>
                )}
              </div>
            </div>
          ) : tab === '相似形态' ? (
            <div className="pr-sample-grid">
              {view.samples.map((s) => (
                <div key={s.security}>
                  <h4>
                    {s.name ?? '名称待补充'} <small>{s.security}</small>　{pct(s.realized_return)}
                  </h4>
                  <Line values={s.close} />
                </div>
              ))}
            </div>
          ) : tab === '模型表现' ? (
            <div className="pr-detail">
              {session?.rounds.length
                ? session.rounds.map((r) => (
                    <article key={r.number}>
                      <h4>
                        第{r.number + 1}轮 · {r.direction.model} · {r.status}
                      </h4>
                      <p>{r.hypothesis}</p>
                      <p>
                        实际特征 {r.prediction?.config?.features?.length ?? '—'}项 / 滚动模型{' '}
                        {r.prediction?.folds?.length ?? '—'}个 / 预测缓存{' '}
                        {r.prediction?.cache_hit ? '复用' : '本轮生成'}
                      </p>
                      <p>模型调用 {r.model_call?.session_id ?? '尚未调用'}</p>
                    </article>
                  ))
                : '开始研究后显示真实模型提案、训练与预测记录。'}
            </div>
          ) : tab === '策略回测' ? (
            <div className="pr-detail">
              {session?.validation
                ? Object.entries(session.validation).map(([name, result]) => (
                    <article key={name}>
                      <h4>{name}</h4>
                      <p>
                        年化 {pct(result.metrics.annual_return)} / 回撤{' '}
                        {pct(result.metrics.max_drawdown)} / 完成交易{' '}
                        {result.metrics.closed_trades ?? '—'}笔
                      </p>
                      <a
                        href={'/api/v2/runs/' + result.run_id + '/report'}
                        target="_blank"
                        rel="noreferrer"
                      >
                        真实账户报告 · {result.run_id}
                      </a>
                    </article>
                  ))
                : '等待真实账户回测与验证，不展示示意成绩。'}
            </div>
          ) : tab === '特征分析' ? (
            <div className="pr-detail">
              <h4>{session ? '本会话特征与参考定义' : '可用特征定义（尚未执行本次研究）'}</h4>
              {session?.rounds.map((r) => (
                <p key={r.number}>
                  第{r.number + 1}轮：{r.prediction?.config?.features?.join('、') ?? '等待特征生成'}
                </p>
              ))}
              52项Qlib Alpha158来源特征已通过实际参考运算类数值对照，rtol=1e-10，atol=1e-12。
              <p>不含未经单位核验的VWAP；ROC保留Ref(close,d)/close。重要性仅为关联，不代表因果。</p>
            </div>
          ) : tab === '候选股票' ? (
            <div className="pr-detail">
              <p>{session?.conclusion ?? '等待冻结研究结果'}。以下为诊断扫描，不自动发布或下单。</p>
              {session?.scan?.length
                ? session.scan.map((s) => (
                    <p key={s.security}>
                      {view.security_names?.[s.security] ?? '名称待补充'} {s.security}　评分{' '}
                      {s.score.toFixed(3)}　{s.action}
                    </p>
                  ))
                : '尚未冻结合格候选或未完成扫描。'}
            </div>
          ) : (
            <div className="pr-detail">
              {session?.conclusion && <Alert type="info" message={session.conclusion} />}
              <p>
                {session && (
                  <a href={'/api/v2/pattern-research/' + session.id + '/export'}>
                    下载完整研究包（模型、策略、原始回测）
                  </a>
                )}
              </p>
              {session?.validation &&
                Object.entries(session.validation).map(([name, result]) => (
                  <p key={name}>
                    <strong>{name}</strong>　年化 {pct(result.metrics.annual_return)} / 回撤{' '}
                    {pct(result.metrics.max_drawdown)}　
                    <a
                      href={'/api/v2/runs/' + result.run_id + '/report'}
                      target="_blank"
                      rel="noreferrer"
                    >
                      原始报告
                    </a>
                  </p>
                ))}
              {session?.rounds.map((r) => (
                <article key={r.number}>
                  <h4>
                    第{r.number + 1}轮 · {r.status}
                  </h4>
                  <p>{r.hypothesis}</p>
                  <p>
                    {JSON.stringify(r.direction)} · 模型会话 {r.model_call?.session_id}
                  </p>
                  {r.run_id && (
                    <a
                      href={'/api/v2/runs/' + r.run_id + '/report'}
                      target="_blank"
                      rel="noreferrer"
                    >
                      真实BulletTrade报告 ↗　{r.run_id}
                    </a>
                  )}
                  <p>
                    年化 {pct(r.metrics?.annual_return)} / 最大回撤 {pct(r.metrics?.max_drawdown)}
                  </p>
                </article>
              ))}
              {!session && '等待研究会话。'}
            </div>
          )}
        </section>
        <section className="pr-card pr-history" id="pr-history">
          <h3>研究记录</h3>
          <div className="pr-history-controls">
            <Select
              placeholder="打开已有会话"
              style={{ minWidth: 320 }}
              value={session?.id}
              options={sessions.map((s) => ({
                value: s.id,
                label: s.id.slice(0, 8) + ' · ' + s.status,
              }))}
              onChange={(id) =>
                action(async () => {
                  setView(empty);
                  setSession(await api<Session>('/' + id));
                })
              }
            />
            <Button onClick={() => newDraft()}>新建研究</Button>
            <Button icon={<ArrowLeftOutlined />} onClick={() => onExit()}>
              返回工作台
            </Button>
          </div>
          <p className="pr-note">
            历史回测不等于前瞻有效性。已知历史不能冒充未见数据；固定证券池与历史交易资格限制随结果保留。未找到稳定优势也属于有效研究结果。
          </p>
        </section>
      </main>
    </div>
  );
}

function Equity({ rows }: { rows: View['equity'] }) {
  const vals = rows.flatMap((r) => [r.strategy, r.benchmark]),
    lo = Math.min(0, ...vals),
    hi = Math.max(1, ...vals),
    span = hi - lo;
  const points = (key: 'strategy' | 'benchmark') =>
    rows
      .map((r, i) => `${35 + (i / (rows.length - 1)) * 460},${170 - ((r[key] - lo) / span) * 145}`)
      .join(' ');
  return (
    <svg viewBox="0 0 510 200" role="img" aria-label="真实策略与基准收益比较">
      {[0, 1, 2, 3].map((i) => (
        <g key={i}>
          <line x1="35" x2="495" y1={25 + i * 48} y2={25 + i * 48} stroke="#edf1f5" />
          <text x="0" y={29 + i * 48} fontSize="10" fill="#8b97a9">
            {(hi - (i * span) / 3).toFixed(0)}%
          </text>
        </g>
      ))}
      <polyline points={points('strategy')} fill="none" stroke="#ff434b" strokeWidth="2" />
      <polyline points={points('benchmark')} fill="none" stroke="#246bff" strokeWidth="1.6" />
      {[0, 0.5, 1].map((t) => (
        <text
          key={t}
          x={35 + t * 460}
          y="195"
          textAnchor={t === 1 ? 'end' : 'start'}
          fontSize="11"
          fill="#8b97a9"
        >
          {rows[Math.round(t * (rows.length - 1))].date}
        </text>
      ))}
    </svg>
  );
}
