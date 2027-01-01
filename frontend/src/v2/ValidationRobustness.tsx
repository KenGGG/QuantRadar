import { useCallback, useEffect, useState, type ReactNode } from 'react';
import { Alert, AutoComplete, Button, Card, Checkbox, Collapse, Empty, Form, Input, InputNumber, Select, Space, Spin, Tabs, Tag } from 'antd';
import './ValidationRobustness.css';

const base = '/api/v2/validation/robustness';
const runPattern = /^[0-9a-f]{32}$/;
const phases: Record<string, string> = { development: '开发段', historical_review: '历史后段', full: '全期间' };
const roles: Record<string, string> = { baseline: '原版', return_candidate: '收益候选', risk_candidate: '回撤候选' };
const statuses: Record<string, string> = { blocked: '配对受阻', completed: '已完成', frozen: '已封存', evaluated: '已揭晓' };
const pct = (n: number | null | undefined) => n == null ? '—' : `${(100 * n).toFixed(2)}%`;
const short = (id: string) => id.slice(0, 8);

type Run = { id: string; name: string; revision: number; start: string | null; end: string | null };
type StudySummary = { id: string; kind: 'rolling' | 'seal'; title: string; status: string; classification: string };
type Metric = { total_return: number; annual_return: number | null; max_drawdown: number };
type Rank = Metric & { rank: number; run_id: string };
type Audit = { run_id?: string; status: string; message: string; fields?: string[]; missing_dates?: string[]; extra_dates?: string[]; missing_count?: number; extra_count?: number; baseline_previous_session?: string; previous_session?: string };
type Registration = { name: string; artifact: { sha256: string }; config_sha256: string; first_session: string; last_session: string };
type Attempt = { at: string; audit: Audit[]; registrations: Record<string, Registration> };
type Test = { series: string; winning_blocks: number; losing_blocks: number; ties: number; complete_blocks: number; p_holm: number | null };
type Inference = { family_size: number; tests: Test[]; block_sessions: number; minimum_nonzero_blocks: number };
type Window = { train_start: string; train_end: string; test_start: string; test_end: string; selected_run_id: string; train_rank: Rank[]; test_rank: Rank[]; baseline_train: Metric; baseline_test: Metric; selected_test: Metric; excess: number; control_tests?: (Metric & { run_id: string })[] };
type Point = { x: number; y: number; run_id: string; mean_test_excess: number };
type Heatmap = { status: string; axes?: [string, string]; grids?: { slice_sha256: string; x: number[]; y: number[]; points: Point[] }[] };
type Rolling = { windows: Window[]; tail_sessions: number; selection_changes: number; wins: number; stability: { run_id: string; selections: number; mean_train_rank: number; mean_test_rank: number; test_rank_first: number; test_wins: number; mean_test_excess: number }[]; parameter_stability: Record<string, Record<string, number>>; heatmap: Heatmap; inference: Inference };
type Reveal = Attempt & { test_start: string; test_end: string; sessions: number; baseline_test: Metric; selected_test: Metric; excess: number; inference: Inference; overlapping_rolling_study?: string };
type Study = Omit<StudySummary, 'title'> & {
  created_at: string;
  protocol: { title: string; train_start?: string; train_end?: string; test_start?: string; test_end?: string; start?: string; end?: string; criterion: string };
  audit: Audit[];
  registrations: Record<string, Registration>;
  assumptions: unknown;
  method: unknown;
  result?: Rolling | Reveal;
  failed_reveals?: Attempt[];
  selection?: { selected_run_id: string; sessions: number; train_rank: Rank[]; baseline_train: Metric };
  selection_sha256?: string;
};
type HistoryMetric = { role: string; variant: string; period: string; cost_multiplier: number; annual_return: number | null; fees_total: number | null; source: string | null; fund_count: number | null; return_wins: number | null; drawdown_wins: number | null; worst_fund_drawdown: number | null };
type Stage = {
  stage: number; metrics: HistoryMetric[]; missing: string[]; freeze: Record<string, unknown> | null;
  sources: { path: string; sha256: string }[]; trace: unknown; rolling: unknown; cross_fund: unknown;
};
type Overview = { runs: Run[]; studies: StudySummary[] };
type StudyForm = {
  control_run_ids?: string[];
  title?: string; baseline_run_id: string; candidate_run_ids: string[]; criterion: string;
  start?: string; end?: string; train_sessions?: number; test_sessions?: number; axis_x?: string; axis_y?: string;
  train_start?: string; train_end?: string; test_start?: string; test_end?: string; previously_viewed?: boolean;
};
type RevealForm = { baseline_run_id: string; selected_run_id: string; previously_viewed: boolean };

async function request<T>(path: string, signal?: AbortSignal, body?: unknown): Promise<T> {
  const response = await fetch(base + path, {
    signal,
    ...(body === undefined ? {} : {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    }),
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    const detail = payload.detail;
    const message = Array.isArray(detail) ? detail.map((item) => item.msg).join('；') : detail;
    throw new Error(message || `请求失败（${response.status}）`);
  }
  return response.json();
}

function Table({ heads, children, label }: { heads: string[]; children: ReactNode; label: string }) {
  return (
    <div className="robust-scroll" role="region" aria-label={label} tabIndex={0}>
      <table className="robust-table">
        <thead><tr>{heads.map((head) => <th key={head} scope="col">{head}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function JsonEvidence({ value }: { value: unknown }) {
  return value == null ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无对应证据" />
    : <pre className="robust-json">{JSON.stringify(value, null, 2)}</pre>;
}

function configName(stage: Stage, row: HistoryMetric) {
  if (stage.stage === 3) return row.variant.replace('hold_60-stop0.08', '持有 60 日 / 保护 8%').replace('hold_60-stop0.06', '持有 60 日 / 保护 6%');
  const config = stage.freeze?.[row.role] as { window?: number; multiple?: number; cooldown?: number; direction?: string } | undefined;
  if (!config) return row.variant;
  return `${config.window} 日 / ${config.multiple} 倍 / ${config.direction === 'down' ? '放量下跌' : '方向不限'} / 冷却 ${config.cooldown} 根`;
}

function Historical({ stages }: { stages: Stage[] }) {
  return <>
    <Alert showIcon type="info" message="已查看 · 历史回顾" description="下表是七只 ETF 独立账户的平均年化。开发段为 2019–2022 年，历史后段为 2023 年初至 2026-10-14。两阶段的历史核对均未确认稳定改进。" />
    <Button href={base + '/history?download=true'}>下载 ETF 研究证据 JSON</Button>
    {stages.map((stage) => (
      <Card key={stage.stage} size="small" title={stage.stage === 2 ? '阶段二 · 放量入场' : '阶段三 · 收盘退出'}>
        {stage.metrics.length ? <Table label="ETF 历史回顾" heads={['方案', '期间', '费率情景', '净年化', '总费用（元）', '收益优于原版', '回撤优于原版', '单标的最差回撤']}>
          {stage.metrics.map((row) => (
            <tr key={`${row.role}-${row.period}-${row.cost_multiplier}`}>
              <td><strong>{roles[row.role]}</strong><small>{configName(stage, row)}</small></td>
              <td>{phases[row.period]}</td><td>{row.cost_multiplier === 1 ? '原费率' : '费用加倍'}</td>
              <td>{pct(row.annual_return)}<small>{row.source || '缺证据'}</small></td>
              <td>{row.fees_total?.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) ?? '—'}</td>
              <td>{row.role !== 'baseline' && row.return_wins != null ? `${row.return_wins}/${row.fund_count}` : '—'}</td>
              <td>{row.role !== 'baseline' && row.drawdown_wins != null ? `${row.drawdown_wins}/${row.fund_count}` : '—'}</td>
              <td>{pct(row.worst_fund_drawdown)}</td>
            </tr>
          ))}
        </Table> : <Empty description="缺少历史成绩证据" />}
        {!!stage.missing.length && <Alert type="warning" showIcon message="部分本地证据缺失" description={stage.missing.join('、')} />}
        <Collapse size="small" items={[
          { key: 'freeze', label: '冻结配置', children: <JsonEvidence value={stage.freeze} /> },
          ...(stage.stage === 2 ? [{ key: 'trace', label: '顺序开发记录', children: <JsonEvidence value={stage.trace} /> }] : []),
          { key: 'rolling', label: '开发期时间顺序回顾', children: <JsonEvidence value={stage.rolling} /> },
          { key: 'funds', label: '逐标的对照', children: <JsonEvidence value={stage.cross_fund} /> },
          { key: 'sources', label: '来源与 SHA-256', children: <JsonEvidence value={stage.sources} /> },
        ]} />
      </Card>
    ))}
  </>;
}

function AuditRows({ rows }: { rows: Audit[] }) {
  if (!rows.length) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无配对记录" />;
  return <Table label="回测配对审计" heads={['回测', '审计结果']}>
    {rows.map((item, index) => <tr key={`${item.run_id}-${item.status}-${index}`}>
      <td className="robust-id">{item.run_id ?? '验证协议'}</td>
      <td>{item.status === 'paired' ? <Tag color="success">通过</Tag> : <Tag color="error">受阻</Tag>}{item.message}
        {item.fields?.length ? <small>{item.fields.join('、')}</small> : null}
        {!!item.missing_count && <small>缺失 {item.missing_count} 日（最多列 30 日） {item.missing_dates?.join('、')}</small>}
        {!!item.extra_count && <small>额外 {item.extra_count} 日（最多列 30 日） {item.extra_dates?.join('、')}</small>}
        {item.status === 'calendar_mismatch' && <small>区间前收盘 原版 {item.baseline_previous_session ?? '初始资金'} · 候选 {item.previous_session ?? '初始资金'}</small>}
      </td>
    </tr>)}
  </Table>;
}

function MetricRows({ rows }: { rows: { label: string; metric: Metric }[] }) {
  return <Table label="收益及回撤" heads={['方案', '区间收益', '年化收益', '最大回撤']}>
    {rows.map(({ label, metric }) => <tr key={label}><td>{label}</td><td>{pct(metric.total_return)}</td><td>{pct(metric.annual_return)}</td><td>{pct(metric.max_drawdown)}</td></tr>)}
  </Table>;
}

function RankRows({ rows, name }: { rows: Rank[]; name: (id: string) => string }) {
  return <Table label="候选排名" heads={['排名', '候选', '区间收益', '年化收益', '最大回撤']}>
    {rows.map((row) => <tr key={row.run_id}><td>{row.rank}</td><td>{name(row.run_id)}</td><td>{pct(row.total_return)}</td><td>{pct(row.annual_return)}</td><td>{pct(row.max_drawdown)}</td></tr>)}
  </Table>;
}

function InferenceTable({ inference, name }: { inference: Inference; name: (id: string) => string }) {
  return <>
    <p>按 {inference.block_sessions} 个交易日分为不重叠区块，对区块相对净收益方向做双侧符号检验。每项至少需 {inference.minimum_nonzero_blocks} 个非平区块，{inference.family_size} 项比较采用 Holm 校正。区块仍可能相关，结果仅用于探索。</p>
    <Table label="多重检验" heads={['对照原版', '胜 / 负 / 平', 'Holm 校正 p 值']}>
      {inference.tests.map((row) => <tr key={row.series}>
        <td>{row.series === 'selected_policy' ? '各窗训练入选方案' : name(row.series)}</td>
        <td>{row.winning_blocks} / {row.losing_blocks} / {row.ties}</td>
        <td>{row.p_holm == null ? '区块不足' : row.p_holm < .0001 ? '< 0.0001' : row.p_holm.toFixed(4)}</td>
      </tr>)}
    </Table>
  </>;
}

function Heatmaps({ map }: { map: Heatmap }) {
  if (map.status === 'not_requested') return null;
  if (!map.grids?.length) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="热图需要至少两个测试窗、每轴至少两个值且参数组合完整。扫描窗口长度时请统一设置预热根数（warmup_bars），其他配置也须相同。" />;
  return <div>
    <p>颜色和数字表示各组合相对原版的平均测试窗区间收益差。比较使用同一配置切片与交易日历。</p>
    {map.grids.map((grid) => {
      const range = Math.max(...grid.points.map((point) => Math.abs(point.mean_test_excess)), .0001);
      return <Table key={grid.slice_sha256} label={`参数热图 ${map.axes?.join(' × ')}`} heads={[`${map.axes?.[1]} × ${map.axes?.[0]}`, ...grid.x.map(String)]}>
        {grid.y.map((y) => <tr key={y}>
          <th scope="row">{y}</th>
          {grid.x.map((x) => {
            const point = grid.points.find((item) => item.x === x && item.y === y);
            const value = point?.mean_test_excess ?? 0;
            const color = value >= 0 ? '22, 155, 98' : '217, 67, 75';
            return <td key={x} title={point?.run_id} style={{ backgroundColor: `rgba(${color},${0.08 + 0.22 * Math.abs(value) / range})` }}>
              {point ? pct(value) : '—'}
            </td>;
          })}
        </tr>)}
      </Table>;
    })}
  </div>;
}

function RollingResult({ result, name }: { result: Rolling; name: (id: string) => string }) {
  return <>
    <p>测试窗胜出 {result.wins}/{result.windows.length}，切换候选 {result.selection_changes} 次，尾部未满窗口 {result.tail_sessions} 日。</p>
    <Table label="跨窗稳定性" heads={['候选', '训练选中', '平均训练排名', '平均测试排名', '测试排名第一', '胜出窗', '平均测试收益差']}>
      {result.stability.map((row) => <tr key={row.run_id}>
        <td>{name(row.run_id)}</td><td>{row.selections}</td><td>{row.mean_train_rank.toFixed(2)}</td>
        <td>{row.mean_test_rank.toFixed(2)}</td><td>{row.test_rank_first}</td><td>{row.test_wins}</td><td>{pct(row.mean_test_excess)}</td>
      </tr>)}
    </Table>
    <Collapse size="small" items={[
      { key: 'parameters', label: '入选参数频数', children: Object.entries(result.parameter_stability).length ? <Table label="入选参数频数" heads={['参数', '参数值', '训练选中次数']}>
        {Object.entries(result.parameter_stability).flatMap(([key, counts]) => Object.entries(counts).map(([value, count]) =>
          <tr key={`${key}=${value}`}><td>{key}</td><td>{value}</td><td>{count}</td></tr>))}
      </Table> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="入选回测没有可汇总的登记参数" /> },
      { key: 'windows', label: '逐窗期间、排名及样本外对照', children: <Collapse size="small" items={result.windows.map((window, i) => ({
        key: window.test_start,
        label: `窗 ${i + 1} · ${window.test_start} 至 ${window.test_end} · 收益差 ${pct(window.excess)}`,
        children: <>
          <p>训练期 {window.train_start} 至 {window.train_end}，入选 {name(window.selected_run_id)}。</p>
          <MetricRows rows={[
            { label: '测试原版', metric: window.baseline_test },
            { label: '测试入选', metric: window.selected_test },
            ...(window.control_tests ?? []).map((metric) => ({ label: `同池对照 · ${name(metric.run_id)}`, metric })),
          ]} />
          <h4>训练排名</h4><RankRows rows={window.train_rank} name={name} />
          <h4>测试排名</h4><RankRows rows={window.test_rank} name={name} />
        </>,
      }))} /> },
      ...(result.heatmap.status === 'not_requested' ? [] : [{ key: 'heatmap', label: '二维参数热图', children: <Heatmaps map={result.heatmap} /> }]),
      { key: 'test', label: '多重检验', children: <InferenceTable inference={result.inference} name={name} /> },
    ]} />
  </>;
}

function RunPicker({ runs, value, onChange, id }: { runs: Run[]; value?: string; onChange?: (id: string) => void; id?: string }) {
  return <AutoComplete id={id} placeholder="选择回测或输入完整运行 ID" value={value} onChange={onChange}
    options={runs.map((run) => ({ value: run.id, label: `${run.name} · v${run.revision} · ${run.start ?? '—'} 至 ${run.end ?? '—'} · ${short(run.id)}` }))}
    filterOption={(query, option) => `${option?.label} ${option?.value}`.toLowerCase().includes(query.toLowerCase())} />;
}

const runRules = [{ required: true, pattern: runPattern, message: '请输入完整的 32 位小写十六进制运行 ID' }];

function Result({ study, runs, busy, evaluate }: { study: Study; runs: Run[]; busy: boolean; evaluate: (data: RevealForm) => void }) {
  const name = (id: string) => study.registrations[id]?.name ? `${study.registrations[id].name} · ${short(id)}` : short(id);
  const rolling = study.result && 'windows' in study.result ? study.result : undefined;
  const reveal = study.result && 'selected_test' in study.result ? study.result : undefined;
  const selection = study.selection;
  const failures = study.failed_reveals ?? [];
  const latestFailure = failures[failures.length - 1];
  const protocol = study.protocol;
  return <Card title={protocol.title || (study.kind === 'seal' ? '独立封存记录' : '滚动验证结果')} size="small">
    <Space wrap><Tag>{statuses[study.status]}</Tag><Tag color="blue">{study.classification === 'prospective_lock' ? '先封存 · 未见性为用户声明' : '已查看 · 历史回顾'}</Tag>
      <Button href={`${base}/studies/${study.id}?download=true`}>下载结果 JSON</Button>
    </Space>
    {study.status === 'blocked' && <Alert type="warning" showIcon message="配对检查受阻，本次未计算验证成绩。" />}
    <p>{study.kind === 'rolling'
      ? `验证区间 ${protocol.start} 至 ${protocol.end}`
      : `训练 ${protocol.train_start} 至 ${protocol.train_end} · 封存测试 ${protocol.test_start} 至 ${protocol.test_end}`}
      {' · '}{protocol.criterion === 'annual_return' ? '按训练年化排序' : '按训练最大回撤排序'}
      {' · 年化按 252 个交易日折算'}</p>
    {rolling && <RollingResult result={rolling} name={name} />}
    {selection && <div>
      <p><strong>封存选择</strong> {name(selection.selected_run_id)} · {selection.sessions} 个训练日</p>
      <p>封存时间 {study.created_at}<br />选择摘要 <code className="robust-id">{study.selection_sha256}</code></p>
      <Collapse size="small" items={[{ key: 'training', label: '训练排名', children: <RankRows rows={selection.train_rank} name={name} /> }]} />
    </div>}
    {study.status === 'frozen' && <Form<RevealForm> key={study.id} layout="vertical" initialValues={{ previously_viewed: true }} onFinish={evaluate}>
      <p>测试回测须按封存测试区间独立启动，并沿用原版与已选候选各自的冻结配置。配对通过后仅揭晓一次。</p>
      <div className="robust-fields">
        <Form.Item name="baseline_run_id" label="原版测试回测" rules={runRules}><RunPicker runs={runs} /></Form.Item>
        <Form.Item name="selected_run_id" label="锁定候选测试回测" rules={runRules}><RunPicker runs={runs} /></Form.Item>
      </div>
      <Form.Item name="previously_viewed" valuePropName="checked"><Checkbox>揭晓前已查看过此测试期间结果</Checkbox></Form.Item>
      <Button type="primary" htmlType="submit" loading={busy}>一次性揭晓</Button>
    </Form>}
    {latestFailure && !reveal && <div><Alert type="warning" showIcon message="最近一次揭晓未通过配对，封存选择仍有效。" />
      <AuditRows rows={latestFailure.audit} /></div>}
    {reveal && <div>
      <p>实际测试 {reveal.test_start} 至 {reveal.test_end} · {reveal.sessions} 个交易日 · 收益差 {pct(reveal.excess)}</p>
      {reveal.overlapping_rolling_study && <Alert type="warning" showIcon message="已存在同原版且期间重叠的滚动回顾，封存结果按历史回顾标记。" />}
      <MetricRows rows={[{ label: '原版', metric: reveal.baseline_test }, { label: '锁定候选', metric: reveal.selected_test }]} />
      <Collapse size="small" items={[{ key: 'test', label: '配对检验', children: <InferenceTable inference={reveal.inference} name={name} /> }]} />
    </div>}
    <Collapse size="small" items={[
      { key: 'audit', label: '配对审计与运行登记', children: <>
        <AuditRows rows={study.audit} />
        {reveal && <AuditRows rows={reveal.audit} />}
        <JsonEvidence value={{ ...study.registrations, ...reveal?.registrations }} />
      </> },
      { key: 'assumptions', label: '冻结成本与执行假设', children: <JsonEvidence value={study.assumptions} /> },
      { key: 'method', label: '计算口径与限制', children: <JsonEvidence value={study.method} /> },
    ]} />
  </Card>;
}

function StudyEditor({ sealed, runs, busy, submit }: { sealed: boolean; runs: Run[]; busy: boolean; submit: (values: StudyForm) => void }) {
  const dates = sealed ? { train_start: '训练开始', train_end: '训练结束', test_start: '测试开始', test_end: '测试结束' }
    : { start: '验证开始', end: '验证结束' };
  return <Card size="small" title={sealed ? '登记并冻结选择' : '运行滚动验证'}>
    <p>{sealed
      ? '先用独立训练回测冻结一个候选。训练和测试期间不得重叠。已有历史按回顾登记，封存在本地记录，无法验证平台之外的历史访问。'
      : '按共同交易日设置窗口。每窗只用训练收益或回撤排名，接着查看紧邻的测试窗。观察的是原回测账本延续的收益，切换候选的再建仓、交易费用和持仓交接未重新模拟。候选历史均按已查看处理。'}</p>
    <Form<StudyForm> layout="vertical" initialValues={{ criterion: 'annual_return', train_sessions: 252, test_sessions: 63, previously_viewed: true }} onFinish={submit}>
      <div className="robust-fields">
        <Form.Item name="title" label="记录名称"><Input maxLength={120} /></Form.Item>
        <Form.Item name="criterion" label="训练排序"><Select options={[
          { value: 'annual_return', label: '年化收益从高到低' }, { value: 'max_drawdown', label: '最大回撤从浅到深' },
        ]} /></Form.Item>
        <Form.Item name="baseline_run_id" label={sealed ? '原版训练回测' : '原版回测'} rules={runRules}><RunPicker runs={runs} /></Form.Item>
        <Form.Item name="candidate_run_ids" label={sealed ? '候选训练回测' : '候选回测'}
          rules={[{ validator: (_, value: string[] | undefined) => value && value.length >= 1 && value.length <= 20 && value.every((id) => runPattern.test(id))
            ? Promise.resolve() : Promise.reject(new Error('请选择或输入 1 至 20 个完整运行 ID')) }]}>
          <Select mode="tags" placeholder="搜索回测，也可粘贴 ID 后回车" tokenSeparators={[',', ' ', '\n']}
            optionFilterProp="label" options={runs.map((run) => ({ value: run.id, label: `${run.name} · v${run.revision} · ${run.start} 至 ${run.end} · ${short(run.id)}` }))}
            maxTagCount="responsive" />
        </Form.Item>
        {Object.entries(dates).map(([key, label]) => <Form.Item key={key} name={key} label={label} rules={[{ required: true, message: '请选择日期' }]}>
          <Input type="date" />
        </Form.Item>)}
        {!sealed && <>
          <Form.Item name="control_run_ids" label="同池对照（选填，不参与选参）"
            rules={[{ validator: (_, value: string[] | undefined) => !value || (value.length <= 4 && value.every((id) => runPattern.test(id)))
              ? Promise.resolve() : Promise.reject(new Error('最多选择 4 个独立的同池回测 ID')) }]}>
            <Select mode="tags" maxCount={4} placeholder="如月度等权、简单动量" tokenSeparators={[',', ' ', '\n']}
              optionFilterProp="label" options={runs.map((run) => ({ value: run.id, label: `${run.name} · v${run.revision} · ${run.start} 至 ${run.end} · ${short(run.id)}` }))}
              maxTagCount="responsive" />
          </Form.Item>
          <Form.Item name="train_sessions" label="每窗训练交易日" rules={[{ required: true, type: 'integer', min: 20, max: 3000 }]}><InputNumber min={20} max={3000} /></Form.Item>
          <Form.Item name="test_sessions" label="每窗测试交易日" rules={[{ required: true, type: 'integer', min: 5, max: 1500 }]}><InputNumber min={5} max={1500} /></Form.Item>
          <Form.Item name="axis_x" label="热图横轴（选填）"><Input placeholder="回测 extras 数值参数名" maxLength={100} /></Form.Item>
          <Form.Item name="axis_y" label="热图纵轴（选填）"><Input placeholder="回测 extras 数值参数名" maxLength={100} /></Form.Item>
        </>}
      </div>
      {sealed && <Form.Item name="previously_viewed" valuePropName="checked"><Checkbox>封存前已查看过测试期间结果</Checkbox></Form.Item>}
      <Button type="primary" htmlType="submit" loading={busy}>{sealed ? '冻结训练选择' : '配对并计算'}</Button>
    </Form>
  </Card>;
}

export default function ValidationRobustness() {
  const [view, setView] = useState('history');
  const [overview, setOverview] = useState<Overview>({ runs: [], studies: [] });
  const [stages, setStages] = useState<Stage[] | null>(null);
  const [study, setStudy] = useState<Study | null>(null);
  const [historyError, setHistoryError] = useState('');
  const [overviewError, setOverviewError] = useState('');
  const [operationError, setOperationError] = useState('');
  const [busy, setBusy] = useState(false);

  const loadOverview = useCallback(async (signal?: AbortSignal) => {
    try {
      setOverview(await request<Overview>('', signal));
      setOverviewError('');
    } catch (error) {
      if (!signal?.aborted) setOverviewError((error as Error).message);
    }
  }, []);
  const loadHistory = useCallback(async (signal?: AbortSignal) => {
    try {
      setStages((await request<{ stages: Stage[] }>('/history', signal)).stages);
      setHistoryError('');
    } catch (error) {
      if (!signal?.aborted) setHistoryError((error as Error).message);
    }
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    void loadOverview(controller.signal);
    void loadHistory(controller.signal);
    return () => controller.abort();
  }, [loadOverview, loadHistory]);

  async function operation(path: string, body?: unknown) {
    setOperationError('');
    setBusy(true);
    try {
      const result = await request<Study>(path, undefined, body);
      setStudy(result);
      setView(result.kind);
      if (body !== undefined) await loadOverview();
    } catch (error) {
      setOperationError((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function submit(values: StudyForm, sealed: boolean) {
    const { axis_x, axis_y, train_sessions, test_sessions, previously_viewed, ...rest } = values;
    if (sealed) {
      void operation('/seals', { ...rest, previously_viewed });
    } else {
      const axes = [axis_x?.trim(), axis_y?.trim()];
      if (axes.some(Boolean) && (!axes.every(Boolean) || axes[0] === axes[1])) {
        setOperationError('热图请填写两个不同的参数名，或将两项留空。');
        return;
      }
      void operation('/rolling', { ...rest, train_sessions, test_sessions, axes: axes[0] ? axes : null });
    }
  }

  return <section className="robust-panel" aria-label="稳健性与封存验证">
    <Tabs activeKey={view} onChange={(key) => { setView(key); setOperationError(''); }} items={[
      { key: 'history', label: 'ETF 历史证据' }, { key: 'rolling', label: '滚动测试' }, { key: 'seal', label: '独立封存' },
    ]} />
    {view === 'history' ? historyError
      ? <Alert type="error" showIcon message={historyError} action={<Button onClick={() => void loadHistory()}>重试</Button>} />
      : stages ? <Historical stages={stages} /> : <Spin aria-label="载入 ETF 证据" />
      : <>
        {overviewError && <Alert type="warning" showIcon message={overviewError} action={<Button onClick={() => void loadOverview()}>重试载入</Button>} />}
        {operationError && <Alert type="error" showIcon message={operationError} />}
        {!overview.runs.length && <Alert type="info" showIcon message="列表暂无已成功且登记日账的回测。已有运行 ID 可直接填写。" />}
        <StudyEditor key={view} sealed={view === 'seal'} runs={overview.runs} busy={busy} submit={(values) => submit(values, view === 'seal')} />
        <Select aria-label="打开已保存的验证记录" placeholder="打开已保存记录" value={study?.kind === view ? study.id : undefined} disabled={busy}
          options={overview.studies.filter((item) => item.kind === view).map((item) => ({
            value: item.id, label: [item.title, short(item.id), statuses[item.status]].filter(Boolean).join(' · '),
          }))} notFoundContent="暂无已保存记录" onChange={(id) => void operation(`/studies/${id}`)} />
        {study?.kind === view && <Result study={study} runs={overview.runs} busy={busy} evaluate={(values) => void operation(`/seals/${study.id}/evaluate`, values)} />}
      </>}
  </section>;
}
