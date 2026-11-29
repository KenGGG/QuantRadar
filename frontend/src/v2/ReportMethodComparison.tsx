import { useState } from 'react';
import type { Repair, RepairProgress, Stability } from './KronosRepair';
import { Alert, Select, Space, Table, Tag, Typography } from 'antd';

export type ReportSummary = {
  id: string;
  title: string;
  institution?: string;
  published_date?: string;
  scope?: string;
  adapter?: string;
  hmm_paper?: number;
  status: string;
  status_label: string;
  reported_return: number | null;
  actual_return: number | null;
  difference_pp: number | null;
  variant_count: number;
  primary_label?: string;
  audit_passed: boolean;
  source_api?: string;
  source_url?: string;
  export_api?: string;
  study?: { metrics: { label: string; value: string }[] };
};
type Candidate = {
  key: string;
  score: number | null;
  observations: number;
  return_spearman?: number | null;
  predicted_return_mean?: number;
  actual_return_mean?: number;
  trigger_count?: number;
  naive_price_spearman?: number | null;
  config: { T: number; top_p: number; lookback: number };
};
export type ReportDetail = ReportSummary & {
  evidence_files?: { label: string; url: string }[];
  inference_repair?: Repair;
  repair_progress?: RepairProgress;
  seed_stability?: Stability;
  naive_baseline?: { metrics: { horizon: number; price_spearman: number | null }[] };
  causality_note: string;
  steps: {
    id: string;
    title: string;
    pages?: number[];
    original: string[];
    disclosure?: string;
    status: string;
    local: string[];
    difference?: string;
    impact?: string;
    verified: boolean;
    cause_confirmed: boolean;
    evidence?: unknown;
  }[];
  monthly_selection: {
    month: string;
    cutoff: string;
    validation_max_target: string;
    winner: Candidate;
    grid: Candidate[];
    test_outcome?: {
      total_return: number;
      held_sessions: number;
      sessions: number;
      exposure: number;
    };
  }[];
  result_variants: {
    id: string;
    label: string;
    accounts: { cost_bps_each_side: number; total_return: number; max_drawdown: number }[];
  }[];
};
const statuses: Record<string, { label: string; color: string }> = {
  corrected: { label: '工程问题已修正', color: 'blue' },
  issue_confirmed: { label: '已确认工程问题', color: 'red' },
  aligned: { label: '主要方法一致', color: 'green' },
  different: { label: '已确认口径差异', color: 'orange' },
  assumption: { label: '原文未披露 · 本地约定', color: 'gold' },
  result_differs: { label: '最终结果不一致', color: 'red' },
  pending: { label: '待执行 / 待补证据', color: 'default' },
};

const pc = (value: number | undefined) => (value == null ? '—' : `${(value * 100).toFixed(3)}%`);
export default function ReportMethodComparison({ report }: { report: ReportDetail }) {
  const [filter, setFilter] = useState('all'),
    [month, setMonth] = useState('');
  const selectedMonth =
    report.monthly_selection.find((m) => m.month === month) ?? report.monthly_selection[0];
  const steps = report.steps.filter((s) => filter === 'all' || s.status !== 'aligned');
  return (
    <div className="report-comparison">
      <Alert
        type="info"
        showIcon
        message="从原报告逐步对照本地执行"
        description={report.causality_note}
      />
      <div className="comparison-toolbar">
        <Space wrap>
          <Tag>共{report.steps.length}个研究步骤</Tag>
          <Tag color="orange">
            {report.steps.filter((s) => s.status !== 'aligned').length}处差异或未明确口径
          </Tag>
        </Space>
        <Select
          aria-label="筛选研究步骤"
          value={filter}
          onChange={setFilter}
          options={[
            { value: 'all', label: '查看全部步骤' },
            { value: 'differences', label: '只看差异与未披露项' },
          ]}
          style={{ minWidth: 210 }}
        />
      </div>
      <nav className="step-navigation" aria-label="研究步骤导航">
        {steps.map((s) => (
          <button
            key={s.id}
            onClick={() =>
              document
                .getElementById('report-step-' + s.id)
                ?.scrollIntoView({ behavior: 'smooth', block: 'start' })
            }
          >
            {report.steps.indexOf(s) + 1}. {s.title}
          </button>
        ))}
      </nav>
      <div className="comparison-column-head" aria-hidden="true">
        <span>原报告如何操作</span>
        <span>本地如何执行 · 差异与证据</span>
      </div>
      {steps.map((step) => {
        const state = statuses[step.status] ?? statuses.pending;
        return (
          <section
            className={'comparison-step comparison-' + step.status}
            id={'report-step-' + step.id}
            key={step.id}
            aria-label={step.title}
          >
            <div className="comparison-step-heading">
              <Typography.Title level={4}>
                {report.steps.indexOf(step) + 1}. {step.title}
              </Typography.Title>
              <Tag color={state.color}>{state.label}</Tag>
            </div>
            <div className="comparison-columns">
              <article className="original-method" aria-label={step.title + '：原报告'}>
                <div className="comparison-side-title">原报告如何操作</div>
                <Space wrap>
                  <Tag>{step.disclosure ?? '原文口径待核对'}</Tag>
                  {step.pages?.length ? (
                    <span className="source-pages">依据：原文第{step.pages.join('、')}页</span>
                  ) : null}
                </Space>
                <ul>
                  {step.original.map((text, i) => (
                    <li key={i}>{text}</li>
                  ))}
                </ul>
              </article>
              <article className="local-method" aria-label={step.title + '：本地执行'}>
                <div className="comparison-side-title">本地执行与实际结果</div>
                <ul>
                  {step.local.map((text, i) => (
                    <li key={i}>{text}</li>
                  ))}
                </ul>
                {step.difference && (
                  <div className="method-difference">
                    <strong>差异 / 未明确点</strong>
                    <p>{step.difference}</p>
                  </div>
                )}
                {step.impact && (
                  <div className="method-impact">
                    <strong>能否解释最终误差</strong>
                    <p>{step.impact}</p>
                    <Tag>
                      {step.cause_confirmed
                        ? '预测差异来源已确认；收益影响未完全归因'
                        : '因果贡献尚未确认'}
                    </Tag>
                  </div>
                )}
                <div className="step-verification">
                  <Tag color={step.verified ? 'green' : 'default'}>
                    {step.verified ? '本地执行证据已核验' : '本地执行证据待补'}
                  </Tag>
                  <span>证据核验与原文一致性分别判断</span>
                </div>
                {step.evidence != null && (
                  <details className="step-evidence">
                    <summary>查看本步骤实际证据</summary>
                    <pre>{JSON.stringify(step.evidence, null, 2)}</pre>
                  </details>
                )}
              </article>
            </div>
            {step.id === 'rolling' && selectedMonth && (
              <details className="monthly-candidates">
                <summary>查看每月48组候选评分与胜出理由</summary>
                <Space wrap style={{ margin: '16px 0' }}>
                  <Select
                    aria-label="选择月度参数验证"
                    value={selectedMonth.month}
                    onChange={setMonth}
                    options={report.monthly_selection.map((m) => ({
                      value: m.month,
                      label: m.month + ' 测试月',
                    }))}
                  />
                  <span>
                    验证月{' '}
                    {String(
                      Number(selectedMonth.month.slice(5)) === 1
                        ? Number(selectedMonth.month.slice(0, 4)) - 1
                        : selectedMonth.month.slice(0, 4),
                    )}
                    -
                    {Number(selectedMonth.month.slice(5)) === 1
                      ? '12'
                      : String(Number(selectedMonth.month.slice(5)) - 1).padStart(2, '0')}{' '}
                    · 最晚成熟目标 {selectedMonth.validation_max_target}
                  </span>
                </Space>
                <p>
                  胜出组合：T={selectedMonth.winner.config.T}，top_p=
                  {selectedMonth.winner.config.top_p}，历史{selectedMonth.winner.config.lookback}
                  条。选择理由：前月已成熟样本的第5日价格Spearman最高；同分按候选ID排序。
                </p>
                {selectedMonth.winner.trigger_count === 0 && (
                  <Alert
                    type="warning"
                    showIcon
                    message="获胜参数在验证期没有任何超过0.5%的买入信号"
                    description="它仍按原协议的价格Spearman最高规则获胜；没有新增按收益回退或改阈值。这是诊断提示，不是额外选参条件。"
                  />
                )}
                <p>
                  验证期预测5日收益均值 {pc(selectedMonth.winner.predicted_return_mean)}
                  ，实际5日收益均值 {pc(
                    selectedMonth.winner.actual_return_mean,
                  )}；朴素价格Spearman{' '}
                  {selectedMonth.winner.naive_price_spearman?.toFixed(6) ?? '—'}。
                </p>
                {selectedMonth.test_outcome && (
                  <p>
                    胜出方案次月零成本账户：收益 {pc(selectedMonth.test_outcome.total_return)}，持仓{' '}
                    {selectedMonth.test_outcome.held_sessions}/{selectedMonth.test_outcome.sessions}{' '}
                    个交易日。仅事后展示，未用于当月选参。
                  </p>
                )}
                <Table<Candidate>
                  rowKey="key"
                  size="small"
                  dataSource={[...selectedMonth.grid].sort(
                    (a, b) =>
                      (b.score ?? -Infinity) - (a.score ?? -Infinity) || a.key.localeCompare(b.key),
                  )}
                  rowClassName={(row) =>
                    row.key === selectedMonth.winner.key ? 'candidate-winner' : ''
                  }
                  scroll={{ x: 1150 }}
                  pagination={{ pageSize: 8 }}
                  columns={[
                    {
                      title: '选择',
                      render: (_, r) =>
                        r.key === selectedMonth.winner.key ? <Tag color="green">胜出</Tag> : '候选',
                    },
                    { title: 'T', render: (_, r) => r.config.T },
                    { title: 'top_p', render: (_, r) => r.config.top_p },
                    { title: '历史条数', render: (_, r) => r.config.lookback },
                    {
                      title: '价格Spearman',
                      dataIndex: 'score',
                      render: (v: number | null) => (v == null ? '无定义' : v.toFixed(6)),
                    },
                    {
                      title: '收益Spearman',
                      dataIndex: 'return_spearman',
                      render: (v: number | null | undefined) =>
                        v == null ? '无定义' : v.toFixed(6),
                    },
                    { title: '预测收益均值', dataIndex: 'predicted_return_mean', render: pc },
                    { title: '实际收益均值', dataIndex: 'actual_return_mean', render: pc },
                    {
                      title: '超过0.5%次数',
                      render: (_, r) =>
                        r.trigger_count == null
                          ? '旧记录未保存'
                          : `${r.trigger_count}/${r.observations}`,
                    },
                    { title: '成熟样本数', dataIndex: 'observations' },
                  ]}
                />
              </details>
            )}
          </section>
        );
      })}
    </div>
  );
}
