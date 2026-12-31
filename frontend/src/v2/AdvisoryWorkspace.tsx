import { Workpaper } from './AdvisoryWorkpaper';
import { type PaperReference } from './workpaperLogic';
import { useEffect, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Drawer,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Spin,
  Switch,
  Tabs,
  Tag,
} from 'antd';
import { CodeOutlined, EditOutlined, HistoryOutlined, PlusOutlined } from '@ant-design/icons';
import {
  advisoryRequest,
  scoped,
  type Portfolio,
  type PortfolioEntry,
  type StrategyChoice,
} from './advisoryApi';
import { advisoryLabel, formatMinute, formatNumber } from './advisoryLogic';
import AdvisoryCenter from './AdvisoryCenter';
import { FeishuPreview, MarketPanel, type Diagnostics } from './AdvisoryMarket';
import './advisoryWorkspace.css';

type EditFields = {
  name?: string;
  strategy_id?: string;
  initial_cash: number;
  auto_push_enabled?: boolean;
  push_time?: string;
};
type EditLog = {
  id: number;
  action: string;
  edited_at: string;
  before: Portfolio | null;
  after: Portfolio;
};
type Run = {
  id: string;
  status: string;
  created_at: string;
  start_date: string;
  end_date: string;
  initial_cash: number;
};
type Signal = PaperReference & {
  title: string;
  generated_at: string;
  kind: string;
  feishu_status: string;
  diagnostics?: Diagnostics;
  body: string;
};
type Activity = { changes: EditLog[]; runs: Run[] };

function EditPortfolio({
  entry,
  existing,
  close,
  saved,
}: {
  entry?: PortfolioEntry;
  existing: PortfolioEntry[];
  close: () => void;
  saved: (id: string) => void;
}) {
  const [options, setOptions] = useState<StrategyChoice[]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [form] = Form.useForm<EditFields>();
  const strategyId = Form.useWatch('strategy_id', form);
  const option = options?.find((s) => s.id === strategyId);
  useEffect(() => {
    if (entry) return;
    const ctrl = new AbortController();
    advisoryRequest<StrategyChoice[]>('/strategy-options', 'GET', undefined, ctrl.signal)
      .then(setOptions)
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) setError(e.message);
      });
    return () => ctrl.abort();
  }, [entry]);
  async function save(values: EditFields) {
    if (busy || (!option && !entry)) return;
    setBusy(true);
    setError('');
    try {
      const name = values.name?.trim() || undefined;
      const result = entry
        ? await advisoryRequest<Portfolio>('/portfolio', 'PATCH', {
            ...values,
            name,
            portfolio_id: entry.id,
          })
        : await advisoryRequest<Portfolio>('/portfolios', 'POST', {
            ...values,
            name,
            revision_id: option?.revision_id,
          });
      saved(result.id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }
  return (
    <Modal
      open
      title={entry ? '编辑策略跟踪' : '接入策略'}
      onCancel={close}
      onOk={() => form.submit()}
      confirmLoading={busy}
      closable={!busy}
      maskClosable={!busy}
      cancelButtonProps={{ disabled: busy }}
      okText={entry ? '保存设置' : '接入跟踪'}
      okButtonProps={{ disabled: !entry && !option }}
    >
      <Form
        layout="vertical"
        form={form}
        onFinish={save}
        initialValues={entry ?? { initial_cash: 1000000 }}
      >
        {entry ? (
          <p>
            {entry.strategy_name} · 固定跟踪 v{entry.revision_number}，编辑源码不会改变本账本。
          </p>
        ) : (
          <Form.Item
            name="strategy_id"
            label="策略工作台"
            rules={[{ required: true, message: '请选择要跟踪的策略' }]}
          >
            <Select
              showSearch
              loading={!options}
              optionFilterProp="label"
              placeholder="搜索策略名称"
              options={options?.map((s) => {
                const duplicate = existing.some((p) => p.revision_id === s.revision_id);
                return {
                  value: s.id,
                  label: s.name + ' · v' + s.revision + (duplicate ? ' · 已接入' : ''),
                  disabled: duplicate,
                };
              })}
            />
          </Form.Item>
        )}
        {!entry && <p>接入后固定版本，单独记账。默认关闭自动推送，可在编辑时开启。</p>}
        <Form.Item
          name="name"
          label="跟踪名称"
          rules={[{ required: !!entry, whitespace: true, message: '请输入跟踪名称' }]}
        >
          <Input maxLength={120} placeholder={option?.name ?? '默认使用策略名称'} />
        </Form.Item>
        <Form.Item
          name="initial_cash"
          label="手工账本初始资金（元）"
          rules={[{ required: true, message: '请填写初始资金' }]}
          extra="修改后会重算本账本的历史收益，不改变模拟仓的回测资金。"
        >
          <InputNumber style={{ width: '100%' }} min={0} max={1e15} precision={2} />
        </Form.Item>
        {entry && (
          <div className="adv-form-grid">
            <Form.Item
              name="auto_push_enabled"
              valuePropName="checked"
              label="自动推送至「投资建议」"
            >
              <Switch />
            </Form.Item>
            <Form.Item
              name="push_time"
              label="交易日盘后推送时间"
              rules={[
                {
                  required: true,
                  pattern: /^(?:(?:1[5-9]|2[0-2]):[0-5]\d|23:(?:[0-2]\d|30))$/,
                  message: '有效时间为 15:00 至 23:30',
                },
              ]}
            >
              <Input type="time" min="15:00" max="23:30" />
            </Form.Item>
          </div>
        )}
        {entry?.tracking_mode === 'snapshot' && (
          <Alert showIcon type="info" message="只推送当日模拟持仓快照，缺少核验数据时只发预警。" />
        )}
        {error && <Alert showIcon type="error" message={error} />}
      </Form>
    </Modal>
  );
}
function EditEvent({ change }: { change: EditLog }) {
  const { before, after } = change;
  return (
    <div className="adv-event">
      <b>
        {before ? '修改设置' : '接入策略'} · {formatMinute(change.edited_at)}
      </b>
      {(!before || before.name !== after.name) && (
        <p>
          跟踪名称　{before && before.name + ' → '}
          {after.name}
        </p>
      )}
      {(!before || before.initial_cash !== after.initial_cash) && (
        <p>
          初始资金　{before && formatNumber(before.initial_cash) + ' → '}
          {formatNumber(after.initial_cash)}
        </p>
      )}
      {(!before ||
        before.auto_push_enabled !== after.auto_push_enabled ||
        before.push_time !== after.push_time) && (
        <p>
          自动推送　
          {before && (before.auto_push_enabled ? '开启 ' : '关闭 ') + before.push_time + ' → '}
          {after.auto_push_enabled ? '开启 ' : '关闭 '}
          {after.push_time}
        </p>
      )}
    </div>
  );
}
function TrackingHistory({ entry, close }: { entry: PortfolioEntry; close: () => void }) {
  const [activity, setActivity] = useState<Activity>();
  const [signals, setSignals] = useState<Signal[]>([]);
  const [error, setError] = useState('');
  useEffect(() => {
    const ctrl = new AbortController();
    Promise.all([
      advisoryRequest<Activity>(
        '/portfolios/' + encodeURIComponent(entry.id) + '/history',
        'GET',
        undefined,
        ctrl.signal,
      ),
      advisoryRequest<Signal[]>(
        scoped('/signals?limit=100', entry.id),
        'GET',
        undefined,
        ctrl.signal,
      ),
    ])
      .then(([events, rows]) => {
        setActivity(events);
        setSignals(rows);
      })
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) setError(e.message);
      });
    return () => ctrl.abort();
  }, [entry.id]);
  return (
    <Drawer title="跟踪记录" open onClose={close} width="min(780px, 100vw)">
      <h3>
        {entry.name}　<Tag>v{entry.revision_number}</Tag>
      </h3>
      {error ? (
        <Alert type="error" message={error} />
      ) : !activity ? (
        <Spin />
      ) : (
        <Tabs
          items={[
            {
              key: 'signals',
              label: '盘后记录',
              children: signals.length ? (
                signals.map((s) => <HistoryRow key={s.id} signal={s} id={entry.id} />)
              ) : (
                <Empty description="该版本暂无盘后记录" />
              ),
            },
            {
              key: 'runs',
              label: '模拟运行',
              children: activity.runs.length ? (
                activity.runs.map((r) => (
                  <div key={r.id} className="adv-event">
                    <b>
                      {r.start_date} 至 {r.end_date}
                    </b>{' '}
                    <Tag>
                      {(
                        {
                          SUCCEEDED: '已完成',
                          FAILED: '失败',
                          RUNNING: '运行中',
                          QUEUED: '排队中',
                        } as Record<string, string>
                      )[r.status] ?? r.status}
                    </Tag>
                    <p>
                      {formatMinute(r.created_at)} · 初始资金 ¥{formatNumber(r.initial_cash)} ·{' '}
                      {r.id.slice(0, 8)}
                    </p>
                  </div>
                ))
              ) : (
                <Empty description="固定版本暂无模拟运行" />
              ),
            },
            {
              key: 'changes',
              label: '设置留痕',
              children: activity.changes.length ? (
                activity.changes.map((c) => <EditEvent key={c.id} change={c} />)
              ) : (
                <Empty description="尚未修改过跟踪设置" />
              ),
            },
          ]}
        />
      )}
    </Drawer>
  );
}
function HistoryRow({ signal: s, id }: { signal: Signal; id: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="adv-event" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>
        <b>{formatMinute(s.generated_at)}</b> · {advisoryLabel(s.kind)}　
        <Tag>{advisoryLabel(s.feishu_status)}</Tag>
      </summary>
      {open && (
        <>
          <FeishuPreview signalId={s.id} portfolioId={id} />
          {s.diagnostics && <Workpaper signal={s} portfolioId={id} compact historical />}
          {s.diagnostics && (
            <MarketPanel data={s.diagnostics} signal={s} portfolioId={id} historical />
          )}
          <pre className="adv-raw">{s.body}</pre>
        </>
      )}
    </details>
  );
}
export default function AdvisoryWorkspace({
  onOpenStrategy,
}: {
  onOpenStrategy: (id: string) => void;
}) {
  const [rows, setRows] = useState<PortfolioEntry[]>();
  const [chosen, setChosen] = useState('');
  const [query, setQuery] = useState('');
  const [page, setPage] = useState(1);
  const [error, setError] = useState('');
  const [editor, setEditor] = useState<PortfolioEntry | 'add'>();
  const [events, setEvents] = useState<PortfolioEntry>();
  const [version, refresh] = useState(0);
  const [savedCount, setSavedCount] = useState(0);
  const lastRequest = useRef(0);
  const focusAccount = useRef('');
  useEffect(() => {
    const ctrl = new AbortController();
    const serial = ++lastRequest.current;
    advisoryRequest<PortfolioEntry[]>('/portfolios', 'GET', undefined, ctrl.signal)
      .then((data) => {
        if (serial !== lastRequest.current || ctrl.signal.aborted) return;
        setRows(data);
        if (focusAccount.current) {
          const index = data.findIndex((row) => row.id === focusAccount.current);
          setPage(index < 0 ? 1 : Math.floor(index / 5) + 1);
          focusAccount.current = '';
        }
        setError('');
        setChosen((prev) => data.find((r) => r.id === prev)?.id ?? data[0]?.id ?? '');
      })
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) setError(e.message);
      });
    return () => ctrl.abort();
  }, [version]);
  const filtered =
    rows?.filter((p) =>
      (p.name + ' ' + p.strategy_name).toLowerCase().includes(query.trim().toLowerCase()),
    ) ?? [];
  const active = rows?.find((r) => r.id === chosen);
  function reload() {
    refresh((v) => v + 1);
  }
  function saved(id: string) {
    focusAccount.current = id;
    setEditor(undefined);
    setChosen(id);
    setQuery('');
    setSavedCount((n) => n + 1);
    setPage(1);
    reload();
  }
  return (
    <div className="adv-workspace">
      <section className="adv-picker">
        <div className="adv-panel-heading">
          <h2>
            策略列表 <small>{rows?.length ?? 0} 个跟踪账户</small>
          </h2>
          <Space wrap>
            <Input.Search
              aria-label="搜索跟踪策略"
              allowClear
              placeholder="搜索跟踪策略"
              value={query}
              onChange={(e) => {
                setQuery(e.target.value);
                setPage(1);
              }}
            />
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditor('add')}>
              接入策略
            </Button>
          </Space>
        </div>
        {error && (
          <Alert
            showIcon
            type="error"
            message={error}
            action={<Button onClick={reload}>重试</Button>}
          />
        )}
        {!rows && !error && <Spin />}
        {rows && !filtered.length && (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的策略" />
        )}
        {filtered.length > 0 && (
          <div className="adv-pick-row adv-pick-header">
            <span>跟踪策略</span>
            <span>盘后通知</span>
            <span>最近跟踪</span>
            <span>操作</span>
          </div>
        )}
        {filtered.slice((page - 1) * 5, page * 5).map((p) => (
          <div key={p.id} className={'adv-pick-row' + (p.id === chosen ? ' is-current' : '')}>
            <button
              type="button"
              className="adv-pick-name"
              aria-pressed={p.id === chosen}
              onClick={() => setChosen(p.id)}
            >
              <b>{p.name}</b>{' '}
              <small>
                v{p.revision_number} · {p.tracking_mode === 'white_horse' ? '策略建议' : '持仓快照'}
              </small>
            </button>
            <span>
              <i className={p.auto_push_enabled ? 'enabled' : ''} />
              {p.auto_push_enabled ? p.push_time + ' 飞书' : '自动推送已关'}
            </span>
            <span>
              {p.last_signal_at
                ? formatMinute(p.last_signal_at) + ' · ' + advisoryLabel(p.last_kind)
                : '暂无盘后记录'}
              <small>
                {p.signal_count} 条跟踪 · {p.execution_count} 笔记账
              </small>
            </span>
            <div className="adv-pick-actions">
              <Button size="small" icon={<EditOutlined />} onClick={() => setEditor(p)}>
                编辑
              </Button>
              <Button size="small" icon={<HistoryOutlined />} onClick={() => setEvents(p)}>
                跟踪记录
              </Button>
              <Button
                size="small"
                type="link"
                title="前往策略工作台编辑最新源码，跟踪版本不变"
                icon={<CodeOutlined />}
                onClick={() => onOpenStrategy(p.strategy_id)}
              >
                策略源码
              </Button>
            </div>
          </div>
        ))}
        {filtered.length > 5 && (
          <Space>
            <Button disabled={page === 1} onClick={() => setPage(page - 1)}>
              上一页
            </Button>
            {page} / {Math.ceil(filtered.length / 5)}
            <Button disabled={page * 5 >= filtered.length} onClick={() => setPage(page + 1)}>
              下一页
            </Button>
          </Space>
        )}
      </section>
      {active && (
        <AdvisoryCenter
          key={active.id + ':' + savedCount}
          portfolioId={active.id}
          onChange={reload}
        />
      )}
      {editor && (
        <EditPortfolio
          existing={rows ?? []}
          entry={editor === 'add' ? undefined : editor}
          saved={saved}
          close={() => setEditor(undefined)}
        />
      )}
      {events && <TrackingHistory entry={events} close={() => setEvents(undefined)} />}
    </div>
  );
}
