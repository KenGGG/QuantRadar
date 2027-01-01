import React, { useEffect, useState, useRef } from 'react';
import ReactDOM from 'react-dom/client';
import {
  ConfigProvider,
  Menu,
  Button,
  Input,
  InputNumber,
  Select,
  Space,
  Table,
  Tag,
  Alert,
  Typography,
  message,
  Modal,
  Checkbox,
} from 'antd';
import dayjs from 'dayjs';
import zhCN from 'antd/locale/zh_CN';
import { CodeOutlined, BarChartOutlined, HistoryOutlined } from '@ant-design/icons';

import 'antd/dist/reset.css';
import './style.css';
import './decision.css';
import './mobile.css';
import Projects, { ProjectData, ProjectRuns } from './Projects';

import AuthGate from './AuthGate';
import HistoricalDatePicker from './HistoricalDatePicker';
const AdvisoryWorkspace = React.lazy(() => import('./AdvisoryWorkspace'));
const ResearchArchive = React.lazy(() => import('./ResearchArchive'));
const DecisionCockpit = React.lazy(() => import('./Decision').then((m) => ({ default: m.DecisionCockpit })));
const DecisionPortfolio = React.lazy(() => import('./Decision').then((m) => ({ default: m.DecisionPortfolio })));
const DataSources = React.lazy(() => import('./DataSources'));
const DataHub = React.lazy(() => import('./DataHub'));
const StrategyEvaluation = React.lazy(() => import('./StrategyEvaluation'));
const BacktestDetail = React.lazy(() => import('./BacktestDetail'));
const Workbench = React.lazy(() => import('./Workbench'));
const StrategyList = React.lazy(() => import('./StrategyList'));
const ResearchWorkspace = React.lazy(() => import('./ResearchWorkspace'));
const ValidationCenter = React.lazy(() => import('./ValidationCenter'));
const EtfVolumeResearch = React.lazy(() => import('./EtfVolumeResearch'));
const ReportReproduction = React.lazy(() => import('./ReportReproduction'));
const PatternResearch = React.lazy(() => import('./PatternResearch'));
type Strategy = {
  id: string;
  name: string;
  revision_id: string;
  revision: number;
  source: string;
  archived?: number;
  updated_at?: string;
  run_count?: number;
};
type Run = {
  id: string;
  status: string;
  created_at: string;
  started_at?: string;
  finished_at?: string;
  revision_id: string;
  request: {
    strategy_name: string;
    start_date: string;
    end_date: string;
    frequency: string;
    initial_cash: number;
    benchmark?: string;
    extras?: unknown;
    data_mode?: string;
    data_requirements?: unknown;
    reference_date?: string;
    execution_model?: string;
  };
  error?: string;
  effective?: { engine_policy?: { strict_data?: boolean }; [key: string]: unknown };
};
async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const controller = new AbortController(),
    timer = setTimeout(() => controller.abort(), 20000);
  try {
    const response = await fetch('/api/v2' + path, {
      method,
      signal: controller.signal,
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined,
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({ detail: response.statusText }));
      throw Error(typeof error.detail === 'string' ? error.detail : JSON.stringify(error.detail));
    }
    return await response.json();
  } catch (e) {
    if (controller.signal.aborted) throw Error('请求超时，请在回测列表确认任务是否已创建，再重试');
    throw e;
  } finally {
    clearTimeout(timer);
  }
}
const SAMPLE = `def initialize(context):
    context.security = '600519.XSHG'
    set_universe([context.security])
    set_option('avoid_future_data', True)
    set_order_cost(OrderCost(open_tax=0, close_tax=0.0005,
        open_commission=0.0003, close_commission=0.0003, min_commission=5), type='stock')

def handle_data(context, data):
    if not context.portfolio.positions:
        order_target(context.security, 100)
`;
const strategySections = [
  { key: 'strategies', label: '策略列表' },
  { key: 'workbench', label: '编辑策略' },
  { key: 'records', label: '记录与报告' },
];
const librarySections = [
  { key: 'projects', label: '复现项目' },
  { key: 'validation', label: '策略验证' },
  { key: 'cockpit', label: '投资驾驶舱' },
  { key: 'portfolio', label: '策略组合' },
  { key: 'archive', label: '研究档案' },
  { key: 'reproduction', label: '研报复现' },
  { key: 'etf-volume', label: 'ETF 成交量研究' },
  { key: 'data', label: '数据与连接' },
  { key: 'research', label: '研究工作区' },
  { key: 'strategy-evaluation', label: '策略评估' },
  { key: 'pattern', label: '自动研究' },
];
const sections = new Set([
  'advisory',
  'hub',
  'library',
  ...strategySections.map((s) => s.key),
  ...librarySections.map((s) => s.key),
]);
function currentSection() {
  const params = new URLSearchParams(location.search);
  const section = params.get('section') ?? '';
  if (sections.has(section)) return section;
  if (params.has('report')) return 'reproduction';
  if (params.has('run')) return 'strategies';
  return 'advisory';
}
function topKey(page: string) {
  if (page === 'advisory' || page === 'hub') return page;
  if (page === 'detail' || strategySections.some((section) => section.key === page)) return 'strategies';
  return 'library';
}
function App({ authStatus }: { authStatus: React.ReactNode }) {
  const [archived, setArchived] = useState<Strategy[]>([]),
    [archiveOpen, setArchiveOpen] = useState(false),
    [page, setPage] = useState(currentSection),
    [strategies, setStrategies] = useState<Strategy[]>([]),
    [selected, setSelected] = useState<Strategy | null>(null),
    [name, setName] = useState('买入持有示例'),
    [source, setSource] = useState(SAMPLE),
    [busy, setBusy] = useState(false),
    [runs, setRuns] = useState<Run[]>([]),
    [active, setActive] = useState<Run | null>(null),
    [logs, setLogs] = useState(''),
    [artifacts, setArtifacts] = useState<{ name: string; bytes: number }[]>([]),
    [frequency, setFrequency] = useState('day'),
    [start, setStart] = useState('2026-09-01'),
    [end, setEnd] = useState('2026-09-30'),
    [cash, setCash] = useState(500000),
    [executionModel, setExecutionModel] = useState('native'),
    [benchmark, setBenchmark] = useState('000300.XSHG'),
    [extras, setExtras] = useState('{}'),
    [refreshData, setRefreshData] = useState(false),
    [dataMode, setDataMode] = useState('prepared'),
    [referenceDate, setReferenceDate] = useState(dayjs().format('YYYY-MM-DD')),
    [error, setError] = useState<string | null>(null);
  const [historyId, setHistoryId] = useState<string | null>(null);
  const [routeSearch, setRouteSearch] = useState(location.search);
  function navigateSection(next: string, validationView?: string) {
    setPage(next);
    const url = new URL(window.location.href);
    url.searchParams.delete('run');
    url.searchParams.delete('project');
    url.searchParams.delete('study');
    if (next === 'validation' && validationView) url.searchParams.set('view', validationView);
    else url.searchParams.delete('view');
    url.searchParams.set('section', next);
    if (next !== 'reproduction') url.searchParams.delete('report');
    if (url.search !== location.search) window.history.pushState(null, '', url);
    setRouteSearch(url.search);
  }
  function openDetail(run: Run) {
    setActive(run);
    setPage('detail');
    const url = new URL(location.href);
    url.searchParams.delete('report');
    url.searchParams.set('section', 'records');
    url.searchParams.set('run', run.id);
    if (url.search !== location.search) history.pushState(null, '', url);
    setRouteSearch(url.search);
  }
  useEffect(() => {
    const id = new URLSearchParams(routeSearch).get('run');
    if (!id || !/^[0-9a-f]{32}$/.test(id)) return;
    let cancelled = false;
    api<Run>('/runs/' + id)
      .then((run) => {
        if (!cancelled) {
          setActive(run);
          setPage('detail');
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [routeSearch]);
  useEffect(() => {
    const changed = () => {
      setRouteSearch(location.search);
      if (!new URLSearchParams(location.search).has('run')) setPage(currentSection());
    };
    window.addEventListener('popstate', changed);
    return () => window.removeEventListener('popstate', changed);
  }, []);
  const actionBusy = useRef(false);
  const logOffset = useRef(0);
  const activeId = useRef<string | null>(null);
  async function refresh() {
    const [s, r] = await Promise.all([
      api<Strategy[]>('/strategies'),
      api<Run[]>('/runs' + (historyId ? '?strategy_id=' + historyId : '')),
    ]);
    setStrategies(s);
    setRuns(r);
  }
  useEffect(() => {
    let cancelled = false;
    api<Strategy[]>('/strategies')
      .then((value) => {
        if (!cancelled) setStrategies(value);
      })
      .catch((error) => {
        if (!cancelled) setError(error.message);
      });
    return () => {
      cancelled = true;
    };
  }, []);
  useEffect(() => {
    let cancelled = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      if (cancelled || inFlight || document.visibilityState !== 'visible') return;
      clearTimeout(timer);
      inFlight = true;
      try {
        const result = await api<Run[]>('/runs' + (historyId ? '?strategy_id=' + historyId : ''));
        if (cancelled) return;
        setRuns(result);
        if (result.some((run) => ['QUEUED', 'RUNNING'].includes(run.status)))
          timer = setTimeout(load, 2000);
      } catch (error) {
        if (!cancelled) setError((error as Error).message);
      } finally {
        inFlight = false;
      }
    }
    void load();
    document.addEventListener('visibilitychange', load);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', load);
    };
  }, [historyId, page, active?.id, active?.status]);
  useEffect(() => {
    if (!active) {
      activeId.current = null;
      logOffset.current = 0;
      setLogs('');
      setArtifacts([]);
      return;
    }
    const id = active.id;
    activeId.current = id;
    logOffset.current = 0;
    setLogs('');
    setArtifacts([]);
    let cancelled = false,
      inFlight = false,
      finished = false;
    async function poll() {
      if (inFlight || finished || document.visibilityState !== 'visible') return;
      inFlight = true;
      try {
        const [run, chunk, files] = await Promise.all([
          api<Run>('/runs/' + id),
          api<{ text: string; offset: number }>(
            '/runs/' + id + '/logs?offset=' + logOffset.current,
          ),
          api<{ name: string; bytes: number }[]>('/runs/' + id + '/artifacts'),
        ]);
        if (cancelled || activeId.current !== id) return;
        finished = !['QUEUED', 'RUNNING'].includes(run.status);
        if (finished) {
          let tail = chunk;
          let fullText = chunk.text;
          while (tail.text && !cancelled) {
            tail = await api<{ text: string; offset: number }>(
              '/runs/' + id + '/logs?offset=' + tail.offset,
            );
            fullText += tail.text;
          }
          const finalFiles = await api<{ name: string; bytes: number }[]>(
            '/runs/' + id + '/artifacts',
          );
          if (cancelled) return;
          clearInterval(timer);
          setActive(run);
          setLogs((old) => old + fullText);
          setArtifacts(finalFiles);
          return;
        }
        setActive(run);
        logOffset.current = chunk.offset;
        setLogs((old) => old + chunk.text);
        setArtifacts(files);
      } catch (e) {
        finished = false;
        if (!cancelled) setError((e as Error).message);
      } finally {
        inFlight = false;
      }
    }
    const timer = setInterval(poll, 1500);
    poll();
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [active?.id]);
  async function action(task: () => Promise<void>) {
    if (actionBusy.current) return;
    actionBusy.current = true;
    setBusy(true);
    setError(null);
    try {
      await task();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      actionBusy.current = false;
      setBusy(false);
    }
  }
  async function save() {
    const s = await api<Strategy>(
      selected ? '/strategies/' + selected.id : '/strategies',
      selected ? 'PUT' : 'POST',
      { name, source },
    );
    setSelected(s);
    await refresh();
    return s;
  }
  function choose(id: string) {
    const next = strategies.find((s) => s.id === id);
    if (!next) {
      setError('未找到当前策略。请刷新页面，或在策略工作台检查该策略是否已归档。');
      return;
    }
    const change = () => {
      setSelected(next);
      setName(next.name);
      setSource(next.source);
      navigateSection('workbench');
    };
    if (source !== (selected?.source ?? SAMPLE) || (selected && name !== selected.name))
      Modal.confirm({ title: '切换会丢弃未保存编辑', onOk: change });
    else change();
  }
  function fresh() {
    const change = () => {
      setSelected(null);
      setName('新策略');
      setSource('');
      setDataMode('prepared');
      setActive(null);
      navigateSection('workbench');
    };
    if (source !== (selected?.source ?? SAMPLE) || (selected && name !== selected.name))
      Modal.confirm({ title: '新建会丢弃未保存编辑', onOk: change });
    else change();
  }
  const statusColor: Record<string, string> = {
    SUCCEEDED: 'green',
    FAILED: 'red',
    RUNNING: 'blue',
    QUEUED: 'gold',
    CANCELLED: 'default',
    INTERRUPTED: 'orange',
  };
  async function restore(run: Run) {
    const revision = await api<{ strategy_id: string; source: string }>(
      '/revisions/' + run.revision_id,
    );
    setSelected(null);
    setName(run.request.strategy_name + ' · 恢复副本');
    setSource(revision.source);
    setStart(run.request.start_date);
    setEnd(run.request.end_date);
    setFrequency(run.request.frequency);
    setCash(run.request.initial_cash);
    setExecutionModel(run.request.execution_model ?? 'native');
    setBenchmark(run.request.benchmark ?? '');
    setExtras(JSON.stringify(run.request.extras ?? {}));
    setRefreshData(false);
    setDataMode('prepared');
    setReferenceDate(run.request.reference_date ?? dayjs().format('YYYY-MM-DD'));
    navigateSection('workbench');
  }
  async function createBlank(newName: string) {
    if (source !== (selected?.source ?? SAMPLE) || (selected && name !== selected.name)) {
      const approved = await new Promise<boolean>((resolve) =>
        Modal.confirm({
          title: '新建会丢弃未保存编辑',
          onOk: () => resolve(true),
          onCancel: () => resolve(false),
        }),
      );
      if (!approved) return false;
    }
    let created = false;
    await action(async () => {
      const s = await api<Strategy>('/strategies', 'POST', { name: newName, source: '' });
      setSelected(s);
      setName(s.name);
      setSource('');
      setDataMode('prepared');
      setActive(null);
      setExtras('{}');
      setRefreshData(false);
      await refresh();
      navigateSection('workbench');
      created = true;
    });
    return created;
  }
  async function launch() {
    if (!source.trim()) {
      setError('请先编写策略代码，再运行回测');
      return;
    }
    await action(async () => {
      const s =
        selected && source === selected.source && name === selected.name ? selected : await save();
      const r = await api<Run>('/runs', 'POST', {
        revision_id: s.revision_id,
        start_date: start,
        end_date: end,
        frequency,
        execution_model: executionModel,
        initial_cash: cash,
        benchmark: benchmark || null,
        extras: JSON.parse(extras),
        data_mode: dataMode,
        refresh_data: refreshData,
        data_requirements: null,
        reference_date: referenceDate,
      });
      setActive(r);
      await refresh();
    });
  }
  return (
    <>
      <Modal
        open={archiveOpen}
        title="已归档策略"
        footer={null}
        onCancel={() => setArchiveOpen(false)}
      >
        <Table
          rowKey="id"
          dataSource={archived}
          columns={[
            { title: '策略', dataIndex: 'name' },
            {
              title: '恢复',
              render: (_, s) => (
                <Button
                  loading={busy}
                  onClick={() =>
                    action(async () => {
                      await api('/strategies/' + s.id + '/restore', 'POST');
                      setArchived((old) => old.filter((x) => x.id !== s.id));
                      await refresh();
                    })
                  }
                >
                  恢复
                </Button>
              ),
            },
          ]}
        />
      </Modal>
      <div className="app-shell">
        <header className="global-header">
          <a
            className="app-logo"
            href="#"
            onClick={(e) => {
              e.preventDefault();
              navigateSection('advisory');
            }}
          >
            <span className="logo-bars">
              <i />
              <i />
              <i />
            </span>
            QuantRadar<small>2</small>
          </a>
          <Menu
            theme="dark"
            mode="horizontal"
            selectedKeys={[topKey(page)]}
            onClick={(e) => navigateSection(e.key)}
            items={[
              { key: 'advisory', label: '投资建议与实盘' },
              { key: 'strategies', label: '策略工作台' },
              { key: 'hub', label: '数据中心' },
              { key: 'library', label: '量化研究院' },
            ]}
          />
          {authStatus}
        </header>
        {topKey(page) === 'library' && (
          <nav className="library-nav" aria-label="量化研究院">
            {librarySections.map((item) => (
              <button
                key={item.key}
                  className={page === item.key || (page === 'library' && item.key === 'archive') ? 'active' : ''}
                onClick={() => navigateSection(item.key)}
              >
                {item.label}
              </button>
            ))}
          </nav>
        )}
        {topKey(page) === 'strategies' && (
          <nav className="library-nav" aria-label="策略工作台">
            {strategySections.map((item) => (
              <button key={item.key} className={page === item.key || (page === 'detail' && item.key === 'records') ? 'active' : ''}
                onClick={() => { if (item.key === 'records') setHistoryId(null); navigateSection(item.key); }}>
                {item.label}
              </button>
            ))}
          </nav>
        )}
        {(page === 'workbench' || page === 'detail' || page === 'records') && (
            <div className="workspace-header">
              <div className="workspace-title">
                <CodeOutlined />
                <span>
                  {page === 'workbench'
                    ? name
                    : page === 'detail'
                      ? active?.request.strategy_name
                      : page === 'records'
                        ? '回测记录'
                        : '数据与连接'}
                </span>
                <small>Python3 · {frequency === 'day' ? '日频' : '分钟'}</small>
              </div>
              <nav className="workspace-tabs" aria-label="策略工作区">
                <button
                  className={page === 'workbench' ? 'active' : ''}
                  onClick={() => navigateSection('workbench')}
                >
                  编辑策略
                </button>
                <button
                  className={page === 'detail' ? 'active' : ''}
                  disabled={!active}
                  onClick={() => active && openDetail(active)}
                >
                  <BarChartOutlined /> 回测详情
                </button>
                <button
                  className={page === 'records' ? 'active' : ''}
                  onClick={() => navigateSection('records')}
                >
                  <HistoryOutlined /> 回测列表
                </button>
              </nav>
            </div>
          )}
        <main
          className={
            page === 'cockpit' || page === 'portfolio'
              ? 'decision-main'
              : page === 'strategies'
                ? 'strategy-list-main'
                : page === 'workbench'
                  ? 'workspace-main'
                  : page === 'detail'
                    ? 'detail-main'
                    : 'page-content'
          }
        >
          {error && <Alert type="error" message={error} closable onClose={() => setError(null)} />}
          {page === 'advisory' && <AdvisoryWorkspace onOpenStrategy={choose} />}
          {page === 'projects' && <Projects request={api} />}
          {page === 'validation' && (
            <ValidationCenter
              view={new URLSearchParams(routeSearch).get('view')}
              navigate={(key) => navigateSection('validation', key)}
            />
          )}
          {page === 'records' && !historyId && <ProjectRuns request={api} />}
          {page === 'cockpit' && <DecisionCockpit />}
          {page === 'portfolio' && <DecisionPortfolio />}
          {page === 'hub' && <DataHub />}
          {(page === 'archive' || page === 'library') && <ResearchArchive />}
          {page === 'strategy-evaluation' && <StrategyEvaluation />}
          {page === 'reproduction' && <ReportReproduction />}
          {page === 'pattern' && (
            <PatternResearch onExit={(target) => navigateSection(target ?? 'strategies')} />
          )}
          {page === 'research' && <ResearchWorkspace />}
          {page === 'strategies' && (
            <StrategyList
              strategies={strategies}
              busy={busy}
              onCreate={createBlank}
              onOpen={choose}
              onHistory={(id) => {
                setHistoryId(id);
                navigateSection('records');
              }}
              onCopy={(id) =>
                action(async () => {
                  await api('/strategies/' + id + '/copy', 'POST');
                  await refresh();
                })
              }
              onArchive={(id) =>
                action(async () => {
                  await api('/strategies/' + id, 'DELETE');
                  await refresh();
                })
              }
              onArchived={() =>
                action(async () => {
                  setArchived(
                    (await api<Strategy[]>('/strategies?include_archived=true')).filter(
                      (s) => s.archived,
                    ),
                  );
                  setArchiveOpen(true);
                })
              }
            />
          )}
          {page === 'workbench' && (
            <Workbench
              initialCash={active?.request.initial_cash ?? cash}
              source={source}
              onSource={setSource}
              busy={busy}
              onSave={() =>
                action(async () => {
                  await save();
                  message.success('已保存新修订');
                })
              }
              onRun={launch}
              submissionError={error}
              runStatus={active?.status}
              runError={active?.error}
              dirty={source !== (selected?.source ?? '') || name !== (selected?.name ?? '')}
              controls={
                <Space className="toolbar editor-toolbar" wrap>
                  <Select
                    disabled={busy}
                    style={{ width: 200 }}
                    placeholder="选择已保存策略"
                    value={selected?.id}
                    options={strategies.map((s) => ({
                      value: s.id,
                      label: s.name + ' · r' + s.revision,
                    }))}
                    onChange={choose}
                  />
                  <Button disabled={busy} onClick={fresh}>
                    新建
                  </Button>
                  <Input
                    style={{ width: 180 }}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                  <Button
                    loading={busy}
                    onClick={() =>
                      action(async () => {
                        await save();
                        message.success('已保存新修订');
                      })
                    }
                  >
                    保存修订
                  </Button>
                  <Button
                    disabled={!selected || busy}
                    onClick={() =>
                      action(async () => {
                        if (!selected) return;
                        const s = await api<Strategy>(
                          '/strategies/' + selected.id + '/copy',
                          'POST',
                        );
                        setSelected(s);
                        setName(s.name);
                        setSource(s.source);
                        await refresh();
                      })
                    }
                  >
                    复制已保存策略
                  </Button>
                  <Button
                    disabled={!selected || busy}
                    onClick={() =>
                      Modal.confirm({
                        title: '归档已保存策略？',
                        content:
                          '修订和回测记录保留，可从归档列表恢复。未保存的编辑保留在当前编辑器。',
                        onOk: () =>
                          action(async () => {
                            if (!selected) return;
                            await api('/strategies/' + selected.id, 'DELETE');
                            setSelected(null);
                            await refresh();
                          }),
                      })
                    }
                  >
                    归档策略
                  </Button>
                  <Button
                    loading={busy}
                    onClick={() =>
                      action(async () => {
                        setArchived(
                          (await api<Strategy[]>('/strategies?include_archived=true')).filter(
                            (s) => s.archived,
                          ),
                        );
                        setArchiveOpen(true);
                      })
                    }
                  >
                    已归档策略
                  </Button>
                </Space>
              }
              settings={
                <>
                  <Select
                    aria-label="成交方式"
                    value={executionModel}
                    onChange={setExecutionModel}
                    options={[
                      { value: 'native', label: '标准行情撮合' },
                      { value: 'daily_open_approximation', label: '日线开盘近似（模拟盘中成交）' },
                    ]}
                  />
                  {executionModel === 'daily_open_approximation' && (
                    <Typography.Text type="warning">
                      盘中交易按当日开盘价模拟，日终按收盘价估值；结果会标注为日线近似。
                    </Typography.Text>
                  )}
                  <Input
                    value={benchmark}
                    onChange={(e) => setBenchmark(e.target.value)}
                    addonBefore="默认基准"
                    style={{ width: 220 }}
                  />
                  <Space className="toolbar" wrap>
                    <Select
                      value={dataMode}
                      onChange={setDataMode}
                      options={[{ value: 'prepared', label: '强制先缓存数据，再本地回测' }]}
                    />
                    <span>复权参考日</span>
                    <HistoricalDatePicker
                      label="复权参考日"
                      value={referenceDate}
                      onChange={setReferenceDate}
                    />
                  </Space>
                  <Checkbox
                    checked={refreshData}
                    onChange={(e) => setRefreshData(e.target.checked)}
                  >
                    重新从 QMT 准备数据
                  </Checkbox>
                  <Typography.Text type="secondary">
                    系统自动识别策略的数据需求，完成缓存和校验后再回测。无需修改策略代码或填写数据清单。
                  </Typography.Text>
                  <Input.TextArea
                    value={extras}
                    onChange={(e) => setExtras(e.target.value)}
                    autoSize={{ minRows: 1, maxRows: 5 }}
                    placeholder="extras JSON 参数"
                  />
                  <Typography.Text type="secondary">
                    手续费、滑点在策略中设置；策略基准优先。任务顺序执行，每次回测冻结代码修订。
                  </Typography.Text>
                </>
              }
              dates={
                <Space className="toolbar backtest-toolbar" wrap>
                  <HistoricalDatePicker label="开始日期" value={start} onChange={setStart} />
                  <span>至</span>
                  <HistoricalDatePicker label="结束日期" value={end} onChange={setEnd} />
                  <Select
                    value={frequency}
                    onChange={setFrequency}
                    options={[
                      { value: 'day', label: '日频' },
                      { value: 'minute', label: '分钟（暂不支持预准备）', disabled: true },
                    ]}
                  />
                  <InputNumber
                    min={1}
                    value={cash}
                    onChange={(v) => v && setCash(v)}
                    addonBefore="￥"
                  />
                  <Tag>Python3</Tag>
                </Space>
              }
              logs={logs}
              runId={active?.id}
              runName={active?.request.strategy_name}
              executionModel={active?.request.execution_model}
              artifacts={artifacts}
              onDetail={() => active && openDetail(active)}
            />
          )}
          {page === 'records' && (
            <>
              <Typography.Title level={4}>
                回测记录
                {historyId && ` · ${strategies.find((s) => s.id === historyId)?.name ?? ''}`}
              </Typography.Title>
              {historyId && <Button onClick={() => setHistoryId(null)}>全部回测</Button>}
              <Table
                rowKey="id"
                dataSource={runs}
                size="small"
                pagination={{ pageSize: 10 }}
                columns={[
                  { title: '策略', render: (_, r) => r.request.strategy_name },
                  {
                    title: '周期',
                    render: (_, r) => r.request.start_date + ' → ' + r.request.end_date,
                  },
                  { title: '频率', render: (_, r) => r.request.frequency },
                  {
                    title: '状态',
                    render: (_, r) => <Tag color={statusColor[r.status]}>{r.status}</Tag>,
                  },
                  {
                    title: '创建时间',
                    dataIndex: 'created_at',
                    render: (v) => dayjs(v).format('MM-DD HH:mm:ss'),
                  },
                  {
                    title: '查看',
                    render: (_, r) => (
                      <Button
                        onClick={() =>
                          action(async () => {
                            openDetail(await api<Run>('/runs/' + r.id));
                          })
                        }
                      >
                        回测详情
                      </Button>
                    ),
                  },
                ]}
              />
            </>
          )}
          {page === 'detail' && active && (
            <BacktestDetail
              run={active}
              logs={logs}
              artifacts={artifacts}
              busy={busy}
              onRestore={() => action(() => restore(active))}
              onReplay={() =>
                action(async () => {
                  setActive(await api<Run>('/runs/' + active.id + '/replay', 'POST', {}));
                  await refresh();
                })
              }
              onStop={() =>
                action(async () => {
                  setActive(await api<Run>('/runs/' + active.id + '/stop', 'POST'));
                  await refresh();
                })
              }
            />
          )}{' '}
          {page === 'etf-volume' && <EtfVolumeResearch />}
          {page === 'data' && (
            <>
              {new URLSearchParams(routeSearch).get('project') && (
                <ProjectData id={new URLSearchParams(routeSearch).get('project')!} request={api} />
              )}
              <DataSources />
            </>
          )}
        </main>
      </div>
    </>
  );
}
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: '#285fa8',
          borderRadius: 6,
          fontSize: 13,
          colorBorder: '#d6dce3',
          colorText: '#24354b',
        },
      }}
    >
      <React.Suspense fallback={<div role="status">正在加载页面…</div>}>
        <AuthGate>{(authStatus) => <App authStatus={authStatus} />}</AuthGate>
      </React.Suspense>
    </ConfigProvider>
  </React.StrictMode>,
);
