import { useCallback, useEffect, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Spin } from 'antd';
import './projects.css';

type Project = {
  id: string;
  title: string;
  source: string;
  question: string;
  kind: string;
  status: string;
  target?: string;
};
type Verification = {
  snapshot_sha256: string;
  source_revision: string;
  differences: string[];
  comparison: Record<string, Record<string, number>>;
};
type Run = {
  id: string;
  project: string;
  created: string;
  status: string;
  error?: string;
  verification?: Verification;
};
type Study = { id: string; title: string };
type Detail = Project & {
  studies: (Study & { revision: string; runs: string[] })[];
  checks: { label: string; ok: boolean; detail: string }[];
  runs: Run[];
  protocol?: { revision: string; as_of: string; symbols: string[] };
};
type Request = <T>(path: string, method?: string, body?: unknown) => Promise<T>;

export function ProjectData({ id, request }: { id: string; request: Request }) {
  const [project, setProject] = useState<Detail>();
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    request<Detail>('/projects/' + encodeURIComponent(id))
      .then((p) => {
        if (live) setProject(p);
      })
      .catch((e) => {
        if (live) setError(e.message);
      });
    return () => {
      live = false;
    };
  }, [id, request]);
  return (
    <section className="qr-panel">
      <a href={projectLink(id)}>← 返回复现项目</a>
      {error && <Alert type="error" message={error} />}
      {project && (
        <>
          <h2>{project.title} · 数据检查</h2>
          {project.checks.map((c) => (
            <div key={c.label} className="qr-check">
              <strong>{c.label}</strong>
              <span className={c.ok ? 'ok' : 'gap'}>{c.ok ? '可用' : '待解决'}</span>
              <p>{c.detail}</p>
            </div>
          ))}
        </>
      )}
    </section>
  );
}
const projectLink = (id: string) => '?section=projects&project=' + encodeURIComponent(id);
const statusName = (s: string) =>
  ({ completed: '计算完成', running: '运行中', failed: '运行失败' })[s] ?? s;
const fmt = (value: number) => (value * 100).toFixed(2) + '%';

function RunRow({ run }: { run: Run }) {
  const [exporting, setExporting] = useState(false);
  const [exportNote, setExportNote] = useState('');
  async function downloadBundle() {
    setExporting(true);
    try {
      const r = await fetch('/api/v2/project-runs/' + run.id + '/bundle', { method: 'POST' });
      if (!r.ok) throw Error((await r.json()).detail);
      const url = URL.createObjectURL(await r.blob());
      const link = document.createElement('a');
      link.href = url;
      link.download = 'weekly-' + run.id + '.zip';
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 30000);
      setExportNote('证据包 SHA-256 · ' + r.headers.get('X-Content-SHA256'));
    } catch (e) {
      setExportNote((e as Error).message);
    } finally {
      setExporting(false);
    }
  }
  const verification = run.verification;
  return (
    <article className="qr-run" id={'run-' + run.id}>
      <div className="qr-run-title">
        <strong>{statusName(run.status)}</strong>
        <time>{new Date(run.created).toLocaleString('zh-CN')}</time>
      </div>
      <code>{run.id}</code>
      {run.error && <Alert type="error" message={run.error} />}
      {verification && (
        <>
          <p>
            {verification.differences.length
              ? '与历史证据存在差异：' + verification.differences.join('、')
              : '七份关键产物与历史基线逐字节一致。'}
          </p>
          <table>
            <caption>原文修正后与本地 QMT · 2020-01-02 至 2026-04-20</caption>
            <thead>
              <tr>
                <th>指标</th>
                <th>作者</th>
                <th>本地</th>
                <th>相差百分点</th>
              </tr>
            </thead>
            <tbody>
              {[
                ['annual_return', '年化收益'],
                ['max_drawdown', '最大回撤'],
                ['total_return', '累计收益'],
              ].map(([key, label]) => {
                const author = verification.comparison.published_after[key],
                  local = verification.comparison.audit_qmt[key];
                return (
                  <tr key={key}>
                    <th>{label}</th>
                    <td>{fmt(author)}</td>
                    <td>{fmt(local)}</td>
                    <td>{((local - author) * 100).toFixed(2)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <details>
            <summary>输入身份与运行证据</summary>
            <p>
              快照 SHA-256 <code>{verification.snapshot_sha256}</code>
            </p>
            <div className="qr-files">
              <Button loading={exporting} onClick={downloadBundle}>
                导出离线复现包
              </Button>
              {[
                'verification.json',
                'coverage.csv',
                'corporate-actions.json',
                'metrics.csv',
                'nav.csv',
                'orders.csv',
                'signals.csv',
                'ranking-check.csv',
                'yearly.csv',
                'audit.json',
              ].map((file) => (
                <a key={file} href={'/api/v2/project-runs/' + run.id + '/files/' + file}>
                  {file}
                </a>
              ))}
            </div>
            {exportNote && <p role="status">{exportNote}</p>}
          </details>
        </>
      )}
    </article>
  );
}

export function ProjectRuns({ request }: { request: Request }) {
  const [runs, setRuns] = useState<Run[]>([]),
    [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    const refresh = () =>
      request<Run[]>('/project-runs')
        .then((rows) => {
          if (live) {
            setRuns(rows);
            setError('');
          }
        })
        .catch((e) => {
          if (live) setError(e.message);
        });
    void refresh();
    const timer = setInterval(refresh, 5000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [request]);
  return (
    <section className="qr-panel">
      <h2>项目复算记录</h2>
      {error && <Alert type="error" message={error} />}
      {runs.length ? (
        runs.map((r) => (
          <a className="qr-list-row" key={r.id} href={projectLink(r.project) + '#run-' + r.id}>
            <strong>ETF 周度轮动</strong>
            <span>{new Date(r.created).toLocaleString('zh-CN')}</span>
            <span>{statusName(r.status)} ↗</span>
          </a>
        ))
      ) : (
        <p>暂无项目复算记录。</p>
      )}
    </section>
  );
}

function ProjectDetail({ id, request }: { id: string; request: Request }) {
  const [data, setData] = useState<Detail>(),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false);
  const [choices, setChoices] = useState<Study[]>();
  const refresh = useCallback(async () => {
    setData(await request<Detail>('/projects/' + encodeURIComponent(id)));
    setError('');
  }, [id, request]);
  useEffect(() => {
    refresh().catch((e) => setError(e.message));
  }, [refresh]);
  const running = data?.runs.some((r) => r.status === 'running');
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => refresh().catch((e) => setError(e.message)), 2500);
    return () => clearInterval(timer);
  }, [refresh, running]);
  useEffect(() => {
    if (data && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
  }, [data?.id]); // Scroll once after the project loads.
  async function submit() {
    setBusy(true);
    try {
      await request('/projects/' + encodeURIComponent(id) + '/runs', 'POST');
      await refresh();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const reportLink = '?section=reproduction&report=' + encodeURIComponent(id);
  return (
    <div className="qr-projects">
      <a href="?section=projects">← 全部复现项目</a>
      {error && <Alert type="error" message={error} />}
      {!data ? (
        !error && <Spin />
      ) : (
        <>
          <header className="qr-page-heading">
            <div>
              <h1>{data.title}</h1>
              <p>{data.question || data.source}</p>
            </div>
            <span className={'qr-state ' + data.kind}>{data.status}</span>
          </header>
          <div className="qr-detail-grid">
            <section className="qr-panel">
              <h2>来源与复现目标</h2>
              <p>
                {data.source.startsWith('https://') ? (
                  <a href={data.source} target="_blank" rel="noreferrer">
                    {data.source}
                  </a>
                ) : (
                  data.source
                )}
              </p>
              {data.protocol && (
                <>
                  <p>
                    锁定修订 <code>{data.protocol.revision}</code>
                  </p>
                  <p>
                    {data.protocol.symbols.length} 只标的（含基准） · 日线截至 {data.protocol.as_of}
                  </p>
                </>
              )}
              {['weekly', 'report'].includes(data.kind) && (
                <a href={reportLink}>查看研究报告与原文对照 →</a>
              )}
              {data.kind === 'blocked' && (
                <a href="/api/v2/projects/full-market-etf/evidence">下载原版接入检查报告</a>
              )}
              {data.kind === 'topic' && <a href={'?section=' + data.target}>打开专题研究 →</a>}
              {data.kind === 'study' && (
                <a href={'?section=research&study=' + id}>打开研究实验及关联运行 →</a>
              )}
              {data.kind === 'draft' && <p>已登记原文与研究目标，等待定义策略规则和数据需求。</p>}
            </section>
            {!!data.checks.length && (
              <section className="qr-panel">
                <h2>运行前检查</h2>
                <a href={'?section=data&project=' + encodeURIComponent(id)}>
                  在数据中心查看项目需求 →
                </a>
                {data.checks.map((c) => (
                  <div className="qr-check" key={c.label}>
                    <strong>{c.label}</strong>
                    <span className={c.ok ? 'ok' : 'gap'}>{c.ok ? '可用' : '待解决'}</span>
                    <p>{c.detail}</p>
                  </div>
                ))}
                {data.kind === 'weekly' && (
                  <Button
                    type="primary"
                    loading={busy}
                    disabled={running || data.checks.some((c) => !c.ok)}
                    onClick={submit}
                  >
                    {running ? '正在复算' : '运行周度轮动复现'}
                  </Button>
                )}
                {data.kind === 'blocked' && (
                  <p>原版运行已阻塞。补齐历史数据与分钟执行适配后再验证。</p>
                )}
              </section>
            )}
          </div>
          <section className="qr-panel">
            <h2>关联研究与策略修订</h2>
            {data.studies.map((study) => (
              <article className="qr-run" key={study.id}>
                <a href={'?section=research&study=' + study.id}>{study.title}</a>
                <p>
                  策略修订 <code>{study.revision}</code>
                </p>
                {study.runs.map((run) => (
                  <p key={run}>
                    <a href={'?section=records&run=' + run}>查看回测 {run}</a>
                  </p>
                ))}
              </article>
            ))}
            {data.kind !== 'study' &&
              (choices ? (
                <>
                  <Select
                    aria-label="选择已有研究"
                    placeholder="选择已有研究"
                    style={{ minWidth: 200 }}
                    options={choices
                      .filter((s) => !data.studies.some((link) => link.id === s.id))
                      .map((s) => ({ value: s.id, label: s.title }))}
                    onChange={async (value) => {
                      try {
                        await request('/projects/' + id + '/studies/' + value, 'PUT');
                        await refresh();
                        setChoices(undefined);
                      } catch (e) {
                        setError((e as Error).message);
                      }
                    }}
                  />{' '}
                  <a href="?section=research">新建研究实验</a>
                </>
              ) : (
                <Button
                  onClick={() =>
                    request<Study[]>('/research')
                      .then(setChoices)
                      .catch((e) => setError(e.message))
                  }
                >
                  关联已有研究
                </Button>
              ))}
          </section>
          {data.kind === 'weekly' && (
            <section className="qr-panel">
              <h2>运行与原文对照</h2>
              {data.runs.length ? (
                data.runs.map((run) => <RunRow key={run.id} run={run} />)
              ) : (
                <p>当前工作区暂无项目运行。历史复现结论可在研究报告中查看。</p>
              )}
            </section>
          )}
        </>
      )}
    </div>
  );
}

export default function Projects({ request }: { request: Request }) {
  const id = new URLSearchParams(location.search).get('project');
  const [items, setItems] = useState<Project[]>(),
    [error, setError] = useState(''),
    [query, setQuery] = useState(''),
    [kind, setKind] = useState('all'),
    [create, setCreate] = useState(false),
    [saving, setSaving] = useState(false);
  const [form] = Form.useForm();
  useEffect(() => {
    if (!id)
      request<Project[]>('/projects')
        .then(setItems)
        .catch((e) => setError(e.message));
  }, [request, id]);
  if (id) return <ProjectDetail id={id} request={request} />;
  const visible = (items ?? []).filter(
    (p) =>
      (kind === 'all' || p.kind === kind) &&
      (p.title + p.source + p.question).toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <div className="qr-projects">
      <header className="qr-page-heading">
        <div>
          <h1>复现项目</h1>
          <p>按项目查看原文、数据缺口、运行结果与验证证据。</p>
        </div>
        <Button type="primary" size="large" onClick={() => setCreate(true)}>
          新建项目
        </Button>
      </header>
      {error && <Alert type="error" message={error} closable onClose={() => setError('')} />}
      <section className="qr-panel">
        <div className="qr-filter">
          <div role="group" aria-label="项目筛选">
            {[
              ['all', '全部项目'],
              ['blocked', '等待数据'],
              ['weekly', '可复算样板'],
              ['draft', '待定义'],
            ].map(([key, label]) => (
              <button key={key} aria-pressed={kind === key} onClick={() => setKind(key)}>
                {label}
              </button>
            ))}
          </div>
          <Input.Search
            placeholder="搜索项目或来源"
            aria-label="搜索项目或来源"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        {!items && !error && <Spin />}
        {items && !visible.length && <p>没有符合条件的项目。</p>}
        {visible.map((p) => (
          <a className="qr-project-row" href={projectLink(p.id)} key={p.id}>
            <div>
              <strong>{p.title}</strong>
              <p>
                {p.kind === 'weekly'
                  ? '固定策略修订 · 本地 QMT 日线复算'
                  : p.kind === 'blocked'
                    ? '缺历史 ETF 主表、基金数据和分钟执行适配'
                    : p.question || p.source}
              </p>
            </div>
            <span className={'qr-state ' + p.kind}>{p.status}</span>
            <span aria-hidden="true">→</span>
          </a>
        ))}
      </section>
      <Modal
        title="新建复现项目"
        open={create}
        onCancel={() => setCreate(false)}
        onOk={() => form.submit()}
        confirmLoading={saving}
        okText="登记项目"
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={async (values) => {
            setSaving(true);
            try {
              const p = await request<{ id: string }>('/projects', 'POST', values);
              location.assign(projectLink(p.id));
            } catch (e) {
              setCreate(false);
              setError((e as Error).message);
            } finally {
              setSaving(false);
            }
          }}
        >
          {[
            ['title', '项目名称', 240],
            ['source', '原文来源或链接', 2000],
            ['question', '复现目标', 4000],
          ].map(([name, label, limit]) => (
            <Form.Item
              key={name}
              name={name}
              label={label}
              rules={[{ required: true, whitespace: true, message: '请填写' + label }]}
            >
              <Input maxLength={Number(limit)} />
            </Form.Item>
          ))}
        </Form>
      </Modal>
    </div>
  );
}
