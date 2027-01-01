import { useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Collapse,
  Empty,
  Input,
  Pagination,
  Select,
  Space,
  Tag,
  Typography,
} from 'antd';
import {
  conclusionNames,
  decisionNames,
  editableConclusion,
  issueNames,
  noticeNames,
  parseRunIds,
  reasonNames,
  stateNames,
  validateReview,
} from './ValidationLedgerLogic';
import type {
  Conclusion,
  DecisionStatus,
  ExperimentState,
  Reason,
  Review,
  UnrunTrial,
} from './ValidationLedgerLogic';
import './ValidationLedger.css';

const endpoint = '/api/v2/validation/ledger';
const pageSize = 12;
const { Text, Title } = Typography;

type Config = { start_date?: string; end_date?: string; frequency?: string };
type StudyOption = { id: string; created_at: string | null; configuration: Config };
type Counts = { total: number; observed: number; states: Partial<Record<ExperimentState, number>> };
type Snapshot = {
  id: string;
  family_id: string;
  source: 'study' | 'manual';
  registered_at: string;
  sequence: number;
  sha256: string;
  counts: Counts;
  conclusion: {
    status: Conclusion | 'selected';
    review_status?: Conclusion;
    selected_trial_id: string | null;
  };
};
type Metrics = {
  start: string;
  end: string;
  total_return: number;
  max_drawdown: number;
  annual_return: number;
  trading_days: number;
  annual_return_extrapolated: boolean;
};
type Trial = {
  id: string;
  run_id: string | null;
  state: ExperimentState;
  issues: string[];
  notices?: string[];
  metrics: Metrics | null;
  decision: Review | null;
  run: { status: string } | null;
  unrun?: UnrunTrial;
};
type RecordDetail = Snapshot & {
  study: (StudyOption & { notes: unknown[] }) | null;
  previous_id: string | null;
  trials: Trial[];
};
type History = { total: number; items: Snapshot[] };
type Verification = {
  snapshot_id: string;
  archive: 'verified';
  source: 'same' | 'changed';
  study_changed: boolean;
  added_trial_ids: string[];
  trials: {
    id: string;
    status: 'same' | 'changed' | 'missing';
    current_state: ExperimentState | null;
    current_issues: string[];
  }[];
};

const displayTime = (value: string | null) =>
  value ? new Date(value).toLocaleString('zh-CN') : '日期缺失';
const percent = (value: number) =>
  new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 2 }).format(value);
const familyName = (item: Snapshot) =>
  `${item.source === 'study' ? '研究' : '手动实验组'} ${item.family_id.split('-')[1].slice(0, 8)}`;
const reasons = Object.entries(reasonNames).map(([value, label]) => ({ value, label }));
const unrunStates = (['not_run', 'rejected', 'missing'] as const).map((value) => ({
  value,
  label: stateNames[value],
}));
const conclusions = (['pending', 'none_selected', 'insufficient'] as const).map((value) => ({
  value,
  label: conclusionNames[value],
}));

function identity() {
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (value) =>
    value.toString(16).padStart(2, '0'),
  ).join('');
}

async function request<T>(path = '', body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(endpoint + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(
      typeof data?.detail === 'string' ? data.detail : `实验登记请求失败（${response.status}）`,
    );
  }
  return response.json() as Promise<T>;
}

async function download(id: string, kind: 'export' | 'results') {
  const response = await fetch(`${endpoint}/${id}/${kind}`, { cache: 'no-store' });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === 'string' ? data.detail : '下载失败。');
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = `validation-${kind === 'export' ? 'evidence' : 'results'}-${id}.json`;
  document.body.append(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function StatusBreakdown({ counts }: { counts: Counts }) {
  return (
    <Space wrap size={[5, 3]}>
      <Text>{counts.total} 项试验</Text>
      {Object.entries(counts.states).map(([status, count]) => (
        <Tag key={status} color={status === 'verified' ? 'green' : undefined}>
          {stateNames[status as ExperimentState]} {count}
        </Tag>
      ))}
    </Space>
  );
}

function Results({ trial, index }: { trial: Trial; index: number }) {
  return (
    <div className="ledger-trial">
      <Space wrap size={[5, 4]}>
        <Text strong>试验 {index + 1}</Text>
        <Tag color={trial.state === 'verified' ? 'green' : undefined}>
          {stateNames[trial.state]}
        </Tag>
        {trial.decision && <Tag color="blue">{decisionNames[trial.decision.status]}</Tag>}
      </Space>
      <Text code className="ledger-wrap">
        {trial.run_id ?? trial.id}
      </Text>
      {trial.decision?.reason && <Text>研究判断原因 · {reasonNames[trial.decision.reason]}</Text>}
      {trial.unrun && <Text>补记原因 · {reasonNames[trial.unrun.reason]}</Text>}
      {trial.issues.map((issue) => (
        <Text key={issue} type="secondary">
          {issueNames[issue] ?? issue}
        </Text>
      ))}
      {trial.notices?.map((notice) => (
        <Text key={notice} type="secondary">
          {noticeNames[notice] ?? notice}
        </Text>
      ))}
      {trial.metrics && (
        <>
          <Text>
            {trial.metrics.start} 至 {trial.metrics.end} · {trial.metrics.trading_days} 个交易日
          </Text>
          <Space wrap>
            <Text>累计收益 {percent(trial.metrics.total_return)}</Text>
            <Text>最大回撤 {percent(trial.metrics.max_drawdown)}</Text>
            <Text>
              年化收益 {percent(trial.metrics.annual_return)}
              {trial.metrics.annual_return_extrapolated ? '（区间折算）' : ''}
            </Text>
          </Space>
        </>
      )}
      <Collapse
        size="small"
        items={[
          {
            key: trial.id,
            label: '试验证据摘要',
            children: <pre className="ledger-json">{JSON.stringify(trial, null, 2)}</pre>,
          },
        ]}
      />
    </div>
  );
}

export default function ValidationLedger() {
  const [studies, setStudies] = useState<StudyOption[]>([]);
  const [studyId, setStudyId] = useState<string>();
  const [studyReady, setStudyReady] = useState(false);
  const [history, setHistory] = useState<History>();
  const [page, setPage] = useState(1);
  const [detail, setDetail] = useState<RecordDetail>();
  const [trialPage, setTrialPage] = useState(1);
  const [verification, setVerification] = useState<Verification>();
  const [editor, setEditor] = useState<RecordDetail>();
  const [reviewTrial, setReviewTrial] = useState<string>();
  const [decisions, setDecisions] = useState<Record<string, Review>>({});
  const [conclusion, setConclusion] = useState<Conclusion>('pending');
  const [runInput, setRunInput] = useState('');
  const [newFamily, setNewFamily] = useState(() => `manual-${identity()}`);
  const [draftState, setDraftState] = useState<UnrunTrial['state']>('not_run');
  const [draftReason, setDraftReason] = useState<Reason>();
  const [unrun, setUnrun] = useState<UnrunTrial[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const activity = useRef(false);
  const registration = useRef<HTMLDivElement>(null);

  async function loadHistory(next = 1, signal?: AbortSignal) {
    const result = await request<History>(
      `?limit=${pageSize}&offset=${(next - 1) * pageSize}`,
      undefined,
      signal,
    );
    if (!signal?.aborted) {
      setHistory(result);
      setPage(next);
    }
  }

  async function loadStudies(signal?: AbortSignal) {
    const result = await request<StudyOption[]>('/studies', undefined, signal);
    if (!signal?.aborted) {
      setStudies(result);
      setStudyReady(true);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    Promise.allSettled([loadStudies(controller.signal), loadHistory(1, controller.signal)]).then(
      (results) => {
        if (controller.signal.aborted) return;
        const failure = results.find((item) => item.status === 'rejected');
        if (failure)
          setError(
            String(failure.reason instanceof Error ? failure.reason.message : failure.reason),
          );
      },
    );
    return () => controller.abort();
  }, []);

  async function action(work: () => Promise<void>) {
    if (activity.current) return;
    activity.current = true;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await work();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '实验登记请求失败。');
    } finally {
      activity.current = false;
      setBusy(false);
    }
  }

  function show(record: RecordDetail) {
    setDetail(record);
    setTrialPage(1);
    setVerification(undefined);
  }

  function edit(record?: RecordDetail) {
    setEditor(record);
    setReviewTrial(undefined);
    setUnrun([]);
    setRunInput('');
    const entries: [string, Review][] = [];
    for (const trial of record?.trials ?? []) {
      if (trial.decision) entries.push([trial.id, trial.decision]);
    }
    setDecisions(Object.fromEntries(entries));
    setConclusion(editableConclusion(record?.conclusion));
    if (record) registration.current?.scrollIntoView({ block: 'start' });
  }

  function addUnrun() {
    if (!draftReason || unrun.length >= 500) return;
    setUnrun([...unrun, { trial_id: identity(), state: draftState, reason: draftReason }]);
    setDraftReason(undefined);
  }

  async function register() {
    validateReview(decisions, conclusion);
    const base = { previous_snapshot_id: editor?.id, decisions, conclusion };
    const record = editor?.study
      ? await request<RecordDetail>(`/studies/${editor.study.id}`, base)
      : await request<RecordDetail>('/manual', {
          ...base,
          family_id: editor?.family_id ?? newFamily,
          run_ids: parseRunIds(runInput),
          unrun,
        });
    show(record);
    edit();
    setNewFamily(`manual-${identity()}`);
    setNotice(`已保存登记记录 · 第 ${record.sequence} 版`);
    await loadHistory();
  }

  const review = editor?.trials.find((trial) => trial.id === reviewTrial);
  const selectedReview = reviewTrial ? decisions[reviewTrial] : undefined;
  const changeReview = (status: DecisionStatus | undefined, reason: Reason | null) => {
    if (!reviewTrial) return;
    const next = { ...decisions };
    if (status) next[reviewTrial] = { status, reason };
    else delete next[reviewTrial];
    setDecisions(next);
  };

  return (
    <section className="validation-ledger" aria-label="实验登记与证据审计">
      <header>
        <Title level={3}>实验登记与证据审计</Title>
        <Text type="secondary">
          登记每次尝试、遗漏与选择。每份快照保留当时的状态，后续判断追加到同一实验组。
        </Text>
      </header>
      {error && <Alert type="error" showIcon message={error} />}
      {notice && <Alert type="success" showIcon message={notice} />}
      <div className="ledger-registration" ref={registration}>
        <Card size="small" title="研究快照">
          {!studyReady && <Text type="secondary">研究列表尚未载入</Text>}
          {studyReady && studies.length === 0 && (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="当前工作区没有研究快照。可在此页登记已有运行。"
            />
          )}
          {studies.length > 0 && (
            <div className="ledger-stack">
              <Select
                aria-label="选择研究快照"
                placeholder="选择要登记的研究"
                showSearch
                optionFilterProp="label"
                value={studyId}
                onChange={setStudyId}
                disabled={busy}
                options={studies.map((study) => ({
                  value: study.id,
                  label: `${study.id.slice(0, 12)} · ${study.configuration.start_date ?? displayTime(study.created_at)}${study.configuration.end_date ? ` 至 ${study.configuration.end_date}` : ''}`,
                }))}
              />
              <Space wrap>
                <Button
                  type="primary"
                  disabled={!studyId || busy}
                  onClick={() =>
                    action(async () => {
                      const record = await request<RecordDetail>(`/studies/${studyId}`, {});
                      show(record);
                      setNotice(`已保存研究快照 · 第 ${record.sequence} 版`);
                      await loadHistory();
                    })
                  }
                >
                  登记所选研究
                </Button>
                <Button
                  disabled={busy}
                  onClick={() =>
                    action(async () => {
                      const batch = await request<{ items: Snapshot[] }>('/studies', {});
                      setNotice(`已核对 ${batch.items.length} 个研究快照`);
                      await loadHistory();
                    })
                  }
                >
                  批量登记全部研究
                </Button>
              </Space>
            </div>
          )}
        </Card>
        <Card
          size="small"
          title={editor ? `为 ${familyName(editor)} 续登判断` : '手动登记已有运行'}
        >
          <div className="ledger-stack">
            {editor && (
              <Text type="secondary">基于第 {editor.sequence} 版。新快照将重新核对运行证据。</Text>
            )}
            {!editor?.study && (
              <>
                <label htmlFor="ledger-run-ids">工作区运行编号</label>
                <Input.TextArea
                  id="ledger-run-ids"
                  rows={2}
                  value={runInput}
                  maxLength={20000}
                  placeholder="每行填写一个 run_id，也可粘贴逗号分隔的编号"
                  onChange={(event) => setRunInput(event.target.value)}
                  disabled={busy}
                />
                <Text strong>添加无运行结果的试验</Text>
                <Space wrap>
                  <Select
                    aria-label="补记试验状态"
                    options={unrunStates}
                    value={draftState}
                    onChange={setDraftState}
                    disabled={busy}
                  />
                  <Select
                    aria-label="补记试验原因"
                    placeholder="选择原因"
                    style={{ minWidth: 145 }}
                    options={reasons}
                    value={draftReason}
                    onChange={setDraftReason}
                    disabled={busy}
                  />
                  <Button disabled={!draftReason || busy || unrun.length >= 500} onClick={addUnrun}>
                    添加试验
                  </Button>
                </Space>
                {unrun.length > 0 && (
                  <Space wrap>
                    {unrun.map((item) => (
                      <Tag
                        key={item.trial_id}
                        closable={!busy}
                        onClose={() =>
                          setUnrun((items) =>
                            items.filter(({ trial_id }) => trial_id !== item.trial_id),
                          )
                        }
                      >
                        {stateNames[item.state]} · {reasonNames[item.reason]}
                      </Tag>
                    ))}
                  </Space>
                )}
              </>
            )}
            {editor && (
              <>
                <Select
                  aria-label="选择试验以登记研究判断"
                  placeholder="选择试验以记录判断"
                  allowClear
                  value={reviewTrial}
                  onChange={setReviewTrial}
                  disabled={busy}
                  options={editor.trials.map((trial, index) => ({
                    value: trial.id,
                    label: `试验 ${index + 1} · ${stateNames[trial.state]}${decisions[trial.id] ? ` · ${decisionNames[decisions[trial.id].status]}` : ''} · ${trial.id.slice(0, 8)}`,
                  }))}
                />
                {review && (
                  <Space wrap>
                    <Select
                      aria-label="试验的研究判断"
                      placeholder="选择判断"
                      allowClear
                      style={{ minWidth: 135 }}
                      value={selectedReview?.status}
                      onChange={(value) => changeReview(value, null)}
                      disabled={busy}
                      options={(Object.keys(decisionNames) as DecisionStatus[]).map((value) => ({
                        value,
                        label: decisionNames[value],
                        disabled: value === 'selected' && review.state !== 'verified',
                      }))}
                    />
                    {(selectedReview?.status === 'rejected' ||
                      selectedReview?.status === 'insufficient') && (
                      <Select
                        aria-label="研究判断原因"
                        placeholder="选择原因"
                        style={{ minWidth: 155 }}
                        options={reasons}
                        value={selectedReview.reason ?? undefined}
                        onChange={(reason) => changeReview(selectedReview.status, reason)}
                        disabled={busy}
                      />
                    )}
                  </Space>
                )}
              </>
            )}
            <Select
              aria-label="整组研究结论"
              options={conclusions}
              value={conclusion}
              onChange={setConclusion}
              disabled={busy}
            />
            <Space wrap>
              <Button
                type="primary"
                disabled={busy || (!editor && !runInput.trim() && !unrun.length)}
                onClick={() => action(register)}
              >
                {editor ? '追加快照' : '创建实验组'}
              </Button>
              {editor && (
                <Button disabled={busy} onClick={() => edit()}>
                  新建手动实验组
                </Button>
              )}
            </Space>
          </div>
        </Card>
      </div>
      <Card
        size="small"
        title="登记历史"
        extra={
          <Button
            size="small"
            disabled={busy}
            onClick={() =>
              action(async () => {
                await Promise.all([loadHistory(), loadStudies()]);
              })
            }
          >
            刷新
          </Button>
        }
      >
        {!history && <Text type="secondary">登记历史尚未载入</Text>}
        {history?.total === 0 && (
          <Empty description="暂无登记快照" image={Empty.PRESENTED_IMAGE_SIMPLE} />
        )}
        {history && history.total > 0 && (
          <div className="ledger-stack">
            {history.items.map((item) => (
              <div className="ledger-history-row" key={item.id}>
                <div className="ledger-stack">
                  <Text strong>
                    {familyName(item)} · 第 {item.sequence} 版
                  </Text>
                  <Text type="secondary">
                    {displayTime(item.registered_at)} · {conclusionNames[item.conclusion.status]}
                  </Text>
                  <StatusBreakdown counts={item.counts} />
                </div>
                <Button
                  disabled={busy}
                  type={detail?.id === item.id ? 'primary' : 'default'}
                  onClick={() =>
                    action(async () => show(await request<RecordDetail>(`/${item.id}`)))
                  }
                >
                  查看快照
                </Button>
              </div>
            ))}
            {history.total > pageSize && (
              <Pagination
                size="small"
                current={page}
                pageSize={pageSize}
                total={history.total}
                showSizeChanger={false}
                disabled={busy}
                onChange={(next) => action(() => loadHistory(next))}
              />
            )}
          </div>
        )}
      </Card>
      {detail && (
        <Card size="small" title={`${familyName(detail)} · 第 ${detail.sequence} 版`}>
          <div className="ledger-stack">
            <StatusBreakdown counts={detail.counts} />
            <Text strong>{conclusionNames[detail.conclusion.status]}</Text>
            {detail.conclusion.selected_trial_id && (
              <Text code className="ledger-wrap">
                {detail.conclusion.selected_trial_id}
              </Text>
            )}
            <Text type="secondary">登记校验摘要</Text>
            <Text code className="ledger-wrap">
              {detail.sha256}
            </Text>
            <Space wrap>
              <Button
                disabled={busy}
                onClick={() =>
                  action(async () => {
                    setVerification(undefined);
                    setVerification(await request<Verification>(`/${detail.id}/verify`));
                  })
                }
              >
                复核当前证据
              </Button>
              <Button disabled={busy} onClick={() => action(() => download(detail.id, 'export'))}>
                下载证据 JSON
              </Button>
              <Button disabled={busy} onClick={() => action(() => download(detail.id, 'results'))}>
                下载结果 JSON
              </Button>
              <Button disabled={busy} onClick={() => edit(detail)}>
                续登并记录判断
              </Button>
            </Space>
            {verification?.snapshot_id === detail.id && (
              <Alert
                showIcon
                type={verification.source === 'same' ? 'success' : 'warning'}
                message={
                  verification.source === 'same'
                    ? '登记校验链通过，来源与登记时一致'
                    : '登记校验链通过，当前来源发生变化'
                }
                description={
                  verification.source === 'changed' && (
                    <div className="ledger-stack">
                      {verification.study_changed && (
                        <Text>研究计划、备注或关联的研究记录发生变化。</Text>
                      )}
                      {verification.added_trial_ids.length > 0 && (
                        <Text>新增 {verification.added_trial_ids.length} 项试验。</Text>
                      )}
                      {verification.trials
                        .filter((item) => item.status !== 'same')
                        .map((item) => (
                          <Text key={item.id} className="ledger-wrap">
                            {item.id} ·{' '}
                            {item.current_state ? stateNames[item.current_state] : '原试验记录缺失'}
                            {item.current_issues.length > 0 &&
                              ` · ${item.current_issues.map((issue) => issueNames[issue] ?? issue).join('、')}`}
                          </Text>
                        ))}
                    </div>
                  )
                }
              />
            )}
            {detail.study && (
              <Collapse
                size="small"
                items={[
                  {
                    key: detail.study.id,
                    label: `研究配置与 ${detail.study.notes.length} 条结论摘要`,
                    children: (
                      <>
                        <Text type="secondary">文本与完整配置以校验摘要登记。</Text>
                        <pre className="ledger-json">{JSON.stringify(detail.study, null, 2)}</pre>
                      </>
                    ),
                  },
                ]}
              />
            )}
            {detail.trials.length === 0 && (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该研究快照没有试验。" />
            )}
            {detail.trials
              .slice((trialPage - 1) * pageSize, trialPage * pageSize)
              .map((trial, index) => (
                <Results key={trial.id} trial={trial} index={(trialPage - 1) * pageSize + index} />
              ))}
            {detail.trials.length > pageSize && (
              <Pagination
                size="small"
                current={trialPage}
                total={detail.trials.length}
                showSizeChanger={false}
                pageSize={pageSize}
                onChange={setTrialPage}
              />
            )}
          </div>
        </Card>
      )}
    </section>
  );
}
