import { useEffect, useState } from 'react';
import { Alert, Button, Input, Select, Space, Table, Typography } from 'antd';

type Experiment = {
  id: string;
  label: string;
  parameters: Record<string, unknown>;
  run_id: string | null;
  run: { status: string; error?: string } | null;
};
type Study = {
  id: string;
  title: string;
  question: string;
  hypothesis: string;
  experiments: Experiment[];
  notes: { conclusion: string; next_step: string; author: string }[];
};
type Strategy = { id: string; name: string; revision_id: string };
type Job = {
  id: string;
  kind: string;
  status: string;
  error?: string;
  stop_reason?: string;
  analyses?: unknown[];
  last_evaluation?: unknown;
};
const percent = (value: unknown) =>
  typeof value === 'number' ? (value * 100).toFixed(2) + '%' : '—';
const ratio = (value: unknown) => (typeof value === 'number' ? value.toFixed(3) : '—');
async function request<T>(path: string, body?: unknown): Promise<T> {
  const r = await fetch('/api/v2' + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok)
    throw Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail));
  return data;
}

export default function ResearchWorkspace() {
  const [dataCheck, setDataCheck] = useState<Record<string, unknown> | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]),
    [budget, setBudget] = useState(3),
    [allowed, setAllowed] = useState('{"allocation":[0.99,0.9,0.8,0.7,0.5]}'),
    [criteria, setCriteria] = useState('{"max_drawdown":0.2}');
  const [studies, setStudies] = useState<Study[]>([]),
    [study, setStudy] = useState<Study | null>(null),
    [strategies, setStrategies] = useState<Strategy[]>([]),
    [revision, setRevision] = useState<string>(),
    [title, setTitle] = useState('ETF仓位与风险研究'),
    [question, setQuestion] = useState('降低仓位能否降低回撤？'),
    [hypothesis, setHypothesis] = useState('降低目标仓位将降低回撤，但风险调整收益需由实验验证。'),
    [config, setConfig] = useState(
      '{"start_date":"2019-01-01","end_date":"2026-10-12","initial_cash":500000,"benchmark":"000300.XSHG"}',
    ),
    [parameters, setParameters] = useState('{"allocation":0.8}'),
    [label, setLabel] = useState('80%仓位'),
    [reason, setReason] = useState('只改变仓位，观察收益与回撤'),
    [conclusion, setConclusion] = useState(''),
    [next, setNext] = useState(''),
    [author, setAuthor] = useState('human'),
    [evidence, setEvidence] = useState<string[]>([]),
    [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [report, setReport] = useState(''),
    [results, setResults] = useState<Record<string, unknown>>({});
  async function refresh(id?: string) {
    setStudies(await request<Study[]>('/research'));
    if (id) setStudy(await request<Study>('/research/' + id));
  }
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
    action(async () => {
      await refresh(new URLSearchParams(location.search).get('study') || undefined);
      setStrategies(await request<Strategy[]>('/strategies'));
    });
  }, []);
  useEffect(() => {
    if (!study) return;
    const id = study.id;
    let cancelled = false,
      inFlight = false;
    setJobs([]);
    setDataCheck(null);
    request<Record<string, unknown>>('/research/' + id + '/data-check')
      .then(setDataCheck)
      .catch((e) => setError(e.message));
    async function poll() {
      if (inFlight) return;
      inFlight = true;
      try {
        const [s, j] = await Promise.all([
          request<Study>('/research/' + id),
          request<Job[]>('/research/' + id + '/jobs'),
        ]);
        if (!cancelled) {
          setStudy(s);
          setJobs(j);
        }
      } catch (e) {
        if (!cancelled) setError((e as Error).message);
      } finally {
        inFlight = false;
      }
    }
    poll();
    const t = setInterval(poll, 3000);
    return () => {
      cancelled = true;
      clearInterval(t);
    };
  }, [study?.id]);
  function download(text: string) {
    const url = URL.createObjectURL(new Blob([text], { type: 'text/markdown;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'research.md';
    a.click();
    URL.revokeObjectURL(url);
  }
  const comparison = Object.entries(results).map(([label, value]) => {
    const result = value as {
      label: string;
      metrics: Record<string, unknown> | null;
      run: { status: string } | null;
    };
    return {
      id: label,
      label: result.label,
      status: result.run?.status ?? 'DRAFT',
      ...result.metrics,
    };
  });
  return (
    <section style={{ maxWidth: 1100, margin: 'auto' }}>
      <Typography.Title level={3}>研究工作区</Typography.Title>
      <p>
        记录问题、实验与结论。可在 <a href="/?section=validation&view=ledger">实验登记</a> 中核对研究证据，
        或进入 <a href="/?section=validation&view=robustness">稳健性验证</a> 比较不同时间段。
      </p>
      {error && <Alert type="error" message={error} />}
      <Space wrap>
        <Select
          style={{ width: 320 }}
          placeholder="选择已有研究"
          value={study?.id}
          options={studies.map((s) => ({ value: s.id, label: s.title }))}
          onChange={(id) =>
            action(async () => {
              setReport('');
              setResults({});
              setEvidence([]);
              await refresh(id);
            })
          }
        />
        <Button
          onClick={() => {
            setStudy(null);
            setReport('');
          }}
        >
          新建研究
        </Button>
      </Space>
      {!study ? (
        <Space direction="vertical" style={{ width: '100%', marginTop: 20 }}>
          <Input
            aria-label="研究标题"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="研究标题"
          />
          <Input.TextArea
            aria-label="研究问题"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <Input.TextArea
            aria-label="研究假设"
            value={hypothesis}
            onChange={(e) => setHypothesis(e.target.value)}
          />
          <Select
            style={{ width: '100%' }}
            placeholder="选择固定策略修订"
            value={revision}
            onChange={setRevision}
            options={strategies.map((s) => ({ value: s.revision_id, label: s.name }))}
          />
          <label>固定回测配置（JSON）</label>
          <Input.TextArea rows={4} value={config} onChange={(e) => setConfig(e.target.value)} />
          <Button
            type="primary"
            loading={busy}
            disabled={!revision}
            onClick={() =>
              action(async () => {
                const s = await request<Study>('/research', {
                  title,
                  question,
                  hypothesis,
                  revision_id: revision,
                  run_config: JSON.parse(config),
                });
                await refresh(s.id);
              })
            }
          >
            创建研究
          </Button>
        </Space>
      ) : (
        <>
          <Typography.Title level={4}>{study.title}</Typography.Title>
          <p>{study.question}</p>
          <p>假设：{study.hypothesis}</p>
          <Space direction="vertical" style={{ width: '100%' }}>
            <Input
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              placeholder="实验名称"
            />
            <Input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="改变什么，为什么"
            />
            <Input.TextArea
              value={parameters}
              onChange={(e) => setParameters(e.target.value)}
              placeholder="参数 JSON"
            />
            <Button
              loading={busy}
              onClick={() =>
                action(async () => {
                  await request('/research/' + study.id + '/experiments', {
                    label,
                    reason,
                    parameters: JSON.parse(parameters),
                    submission_key: crypto.randomUUID(),
                  });
                  await refresh(study.id);
                })
              }
            >
              保存实验配置
            </Button>
          </Space>
          <Button
            loading={busy}
            style={{ marginTop: 16 }}
            onClick={() =>
              action(async () => {
                const pairs = await Promise.all(
                  study.experiments.map(
                    async (e) =>
                      [e.id, await request('/research/experiments/' + e.id + '/result')] as const,
                  ),
                );
                setResults(Object.fromEntries(pairs));
              })
            }
          >
            比较全部实验
          </Button>
          <Table
            rowKey="id"
            scroll={{ x: 700 }}
            dataSource={study.experiments}
            pagination={false}
            columns={[
              { title: '实验', dataIndex: 'label' },
              { title: '参数', render: (_, e) => JSON.stringify(e.parameters) },
              { title: '状态', render: (_, e) => e.run?.status ?? 'DRAFT' },
              {
                title: '操作',
                render: (_, e) => (
                  <Space>
                    <Button
                      disabled={busy || !!e.run_id}
                      onClick={() =>
                        action(async () => {
                          await request('/research/experiments/' + e.id + '/run', {});
                          await refresh(study.id);
                        })
                      }
                    >
                      运行
                    </Button>
                    <Button
                      disabled={!e.run_id}
                      onClick={() =>
                        action(async () => {
                          const result = await request('/research/experiments/' + e.id + '/result');
                          setResults((old) => ({ ...old, [e.id]: result }));
                        })
                      }
                    >
                      读取结果
                    </Button>
                    {e.run_id && (
                      <a
                        href={'/api/v2/runs/' + e.run_id + '/report'}
                        target="_blank"
                        rel="noreferrer"
                      >
                        原生报告
                      </a>
                    )}
                  </Space>
                ),
              },
            ]}
          />
          {!!comparison.length && (
            <Table
              rowKey="id"
              scroll={{ x: 700 }}
              dataSource={comparison}
              pagination={false}
              columns={[
                { title: '实验', dataIndex: 'label' },
                { title: '状态', dataIndex: 'status' },
                { title: '累计收益', dataIndex: 'total_return', render: percent },
                { title: '年化收益', dataIndex: 'annual_return', render: percent },
                { title: '最大回撤', dataIndex: 'max_drawdown', render: percent },
                { title: 'Sharpe', dataIndex: 'sharpe', render: ratio },
                { title: 'Calmar', dataIndex: 'calmar', render: ratio },
              ]}
            />
          )}
          <Typography.Title level={4}>研究结论</Typography.Title>
          {study.notes.map((n, i) => (
            <p key={i}>
              {n.author}：{n.conclusion}
              <br />
              下一步：{n.next_step}
            </p>
          ))}
          <Space direction="vertical" style={{ width: '100%' }}>
            <Select
              value={author}
              onChange={setAuthor}
              options={[
                { value: 'human', label: '人工分析' },
                { value: 'hermes', label: '粘贴 Hermes 分析' },
              ]}
            />
            <Select
              mode="multiple"
              style={{ width: '100%' }}
              placeholder="关联证据实验"
              value={evidence}
              onChange={setEvidence}
              options={study.experiments.map((e) => ({ value: e.id, label: e.label }))}
            />
            <Input.TextArea
              rows={4}
              value={conclusion}
              onChange={(e) => setConclusion(e.target.value)}
              placeholder="支持、反驳或证据不足；说明局限"
            />
            <Input.TextArea
              value={next}
              onChange={(e) => setNext(e.target.value)}
              placeholder="下一轮研究"
            />
            <Button
              disabled={!conclusion.trim()}
              loading={busy}
              onClick={() =>
                action(async () => {
                  await request('/research/' + study.id + '/notes', {
                    conclusion,
                    next_step: next,
                    experiment_ids: evidence,
                    author,
                  });
                  setConclusion('');
                  await refresh(study.id);
                })
              }
            >
              保存分析
            </Button>
            <Button
              loading={busy}
              onClick={() =>
                action(async () => {
                  const r = await fetch('/api/v2/research/' + study.id + '/report');
                  if (!r.ok) throw Error(await r.text());
                  const text = await r.text();
                  setReport(text);
                  download(text);
                  await request('/research/' + study.id + '/export', {});
                })
              }
            >
              导出给 Hermes 的研究包
            </Button>
          </Space>
          <details>
            <summary>查看完整研究包</summary>
            <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{report}</pre>
          </details>
        </>
      )}
      {study && (
        <>
          <Alert
            type="info"
            message="研究前数据检查"
            description={
              <>
                <p>
                  {(
                    {
                      limited: '可进行固定池探索',
                      blocked: '数据不足',
                      pending: '需求待明确',
                    } as Record<string, string>
                  )[String(dataCheck?.status)] || '尚未检查'}{' '}
                  ? 执行前还会核对实际准备的数据
                </p>
                <p>固定池结果不代表全市场有效。历史ST、精确涨跌停仍未通过验证。</p>
                <details>
                  <summary>检查明细</summary>
                  <pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify(dataCheck, null, 2)}</pre>
                </details>
              </>
            }
          />
          <Typography.Title level={4}>Hermes 与自动研究</Typography.Title>
          <p>
            Hermes
            分析使用已安装应用的模型配置。自动研究按限定参数运行，保存每轮分析；实验次数和总时长到达上限即停止。
          </p>
          <Space direction="vertical" style={{ width: '100%' }}>
            <Button
              disabled={busy || jobs.some((j) => j.status === 'RUNNING')}
              onClick={() =>
                action(async () => {
                  await request('/research/' + study.id + '/jobs', {
                    kind: 'analysis',
                    submission_key: crypto.randomUUID(),
                  });
                  setJobs(await request<Job[]>('/research/' + study.id + '/jobs'));
                })
              }
            >
              交给 Hermes 分析
            </Button>
            <label>最多新增实验次数</label>
            <Select
              value={budget}
              onChange={setBudget}
              options={[1, 2, 3, 5, 10].map((value) => ({ value, label: String(value) }))}
            />
            <label>允许参数与候选值（每轮只改变一个参数）</label>
            <Input.TextArea value={allowed} onChange={(e) => setAllowed(e.target.value)} />
            <label>固定评价条件（比例用小数）</label>
            <Input.TextArea value={criteria} onChange={(e) => setCriteria(e.target.value)} />
            <Button
              type="primary"
              disabled={busy || jobs.some((j) => j.status === 'RUNNING')}
              onClick={() =>
                action(async () => {
                  await request('/research/' + study.id + '/jobs', {
                    kind: 'auto',
                    max_experiments: budget,
                    max_seconds: 1800,
                    allowed_parameters: JSON.parse(allowed),
                    criteria: JSON.parse(criteria),
                    submission_key: crypto.randomUUID(),
                  });
                  setJobs(await request<Job[]>('/research/' + study.id + '/jobs'));
                })
              }
            >
              启动 AutoResearch（最多30分钟）
            </Button>
          </Space>
          <Table
            rowKey="id"
            dataSource={jobs}
            pagination={false}
            columns={[
              { title: '任务', dataIndex: 'kind' },
              { title: '状态', dataIndex: 'status' },
              {
                title: '说明',
                render: (_, j) => j.error ?? j.stop_reason ?? '等待 Hermes 或回测结果',
              },
              {
                title: '操作',
                render: (_, j) =>
                  j.status === 'RUNNING' ? (
                    <Button
                      danger
                      onClick={() =>
                        action(async () => {
                          await request('/research/jobs/' + j.id + '/stop', {});
                          setJobs(await request<Job[]>('/research/' + study.id + '/jobs'));
                        })
                      }
                    >
                      停止研究
                    </Button>
                  ) : null,
              },
            ]}
          />
        </>
      )}
    </section>
  );
}
