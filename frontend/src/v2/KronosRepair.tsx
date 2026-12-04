import { Alert, Descriptions, Table, Tag } from 'antd';
export type Repair = {
  status?: string;
  policy?: string;
  primary_seed?: number;
  legacy?: { trained?: Pair; base?: Pair };
  invariance?: { passed: boolean; full_signal_dates: number };
  training_weights_unchanged?: boolean;
};
type Pair = {
  pairs: number;
  same_seed: number;
  signal_flips: number;
  mean_absolute_return_difference: number;
};
export type RepairProgress = {
  active_runs?: number;
  completed_runs?: number;
  total_runs?: number;
  stage: string;
  model?: string;
  experiment_seed?: number;
  task?: string;
  completed_month?: string;
  completed_months?: number;
  total_months?: number;
};
export type Stability = {
  primary_seed: number;
  seeds: number[];
  rows: { seed: number; variant: string; cost_bps_each_side: number; total_return: number }[];
  aggregates: {
    variant: string;
    cost_bps: number;
    median: number;
    minimum: number;
    maximum: number;
    sample_std: number;
  }[];
  signal_disagreement: Record<
    string,
    { dates: number; any_seed_disagreement: number; mean_pairwise_flip_rate: number }
  >;
  winner_stability: { month: string; distinct_winners: number; winners: Record<string, string> }[];
};
const pct = (n: number | undefined) => (n == null ? '—' : `${(n * 100).toFixed(2)}%`);
export default function KronosRepair({
  repair,
  progress,
  stability,
  naive,
}: {
  repair?: Repair;
  progress?: RepairProgress | null;
  stability?: Stability;
  naive?: { metrics: { horizon: number; price_spearman: number | null }[] };
}) {
  if (!repair) return null;
  const ready = repair.status === 'audited';
  const stages: Record<string, string> = {
    parallel_recompute: '多seed并行推理与实际断点恢复',
    fixed: '固定参数预测',
    rolling: '月度选参',
    inference: '生成预测',
    invariance: '整段一致性验证',
    awaiting_independent_audit: '等待独立核算',
    complete: '修正结果核算完成',
  };
  const pairs = [
    { model: '微调模型', ...repair.legacy?.trained },
    { model: '原始模型', ...repair.legacy?.base },
  ].filter((p) => p.pairs != null);
  const aggregate = stability?.aggregates.find(
    (a) => a.variant === 'finetuned-rolling' && a.cost_bps === 0,
  );
  const rowValue = (seed: number, variant: string, cost: number) =>
    stability?.rows.find(
      (r) => r.seed === seed && r.variant === variant && r.cost_bps_each_side === cost,
    )?.total_return;
  const naive5 = naive?.metrics.find((m) => m.horizon === 5);
  return (
    <section aria-label="随机身份修正与稳定性验证" style={{ margin: '20px 0' }}>
      <Alert
        type={ready ? 'success' : 'warning'}
        showIcon
        message={
          ready ? '随机身份已修正，整段一致性与独立核算通过' : '已确认旧随机身份缺陷，修正重跑中'
        }
        description={
          ready
            ? '同模型、输入、日期、参数、采样数和实验seed确定唯一预测；任务名、分批、顺序和恢复位置不再改变预测。旧结果保留在“旧随机协议”版本中。'
            : '当前已有收益为旧随机协议归档对照，不是修正后的新结果。使用原有微调权重重跑，不重新训练或强制选择最后一轮；完成独立核算后才发布修正主结果。'
        }
      />
      {progress && !ready && (
        <p>
          <Tag color="blue">{stages[progress.stage] ?? progress.stage}</Tag>
          {progress.model === 'trained'
            ? '微调模型'
            : progress.model === 'base'
              ? '原始模型'
              : ''}{' '}
          {progress.experiment_seed ? `实验seed ${progress.experiment_seed}` : ''}{' '}
          {progress.completed_month
            ? `已完成 ${progress.completed_month}，${progress.completed_months}/${progress.total_months}个月`
            : ''}{' '}
          {progress.task ?? ''}{' '}
          {progress.completed_runs != null
            ? `已完成 ${progress.completed_runs}/${progress.total_runs} 组冻结任务，仍在计算 ${progress.active_runs} 组`
            : ''}
        </p>
      )}
      {!!pairs.length && (
        <>
          <p>
            旧冻结文件的独立配对统计：同日期、同模型和同参数，仅任务入口不同就产生了不同随机预测。
          </p>
          <Table
            rowKey="model"
            size="small"
            pagination={false}
            scroll={{ x: 680 }}
            dataSource={pairs}
            columns={[
              { title: '模型', dataIndex: 'model' },
              { title: '配对日期', dataIndex: 'pairs' },
              { title: 'seed相同', dataIndex: 'same_seed' },
              { title: '买入信号翻转', dataIndex: 'signal_flips' },
              {
                title: '预测收益平均绝对差',
                dataIndex: 'mean_absolute_return_difference',
                render: (v: number) => `${(v * 100).toFixed(3)} 个百分点`,
              },
            ]}
          />
        </>
      )}
      {ready && (
        <p>
          <Tag color="green">全区间真实重推理</Tag>微调固定版
          {repair.invariance?.full_signal_dates ?? 184}
          个时点已验证整段、奇偶分段、换入口、反序与恢复一致，并检验未来价格扰动。修正不承诺恢复研报33.9%。
        </p>
      )}
      {naive5 && (
        <Alert
          style={{ marginTop: 12 }}
          type="info"
          showIcon
          message={`朴素预测对照：第5日价格Spearman ${naive5.price_spearman?.toFixed(4) ?? '无定义'}`}
          description="直接预测未来价格等于今天收盘价，无需模型；预测收益恒为0、无买入信号、收益相关性无定义。价格水平相关高不能单独证明交易预测有效。"
        />
      )}
      {stability && (
        <>
          <h4>预先固定的5组seed：全部报告，不挑最高收益</h4>
          <p>
            主结果始终使用seed {stability.primary_seed}
            ；2025年已经被检查过，这些重跑与消融属于工程修正和事后诊断，不作为新样本外验证。
          </p>
          {aggregate && (
            <Descriptions
              bordered
              size="small"
              column={{ xs: 1, sm: 3 }}
              items={[
                { key: 'median', label: '滚动版零成本收益中位数', children: pct(aggregate.median) },
                {
                  key: 'range',
                  label: '5个seed收益范围',
                  children: `${pct(aggregate.minimum)} 至 ${pct(aggregate.maximum)}`,
                },
                { key: 'std', label: '收益样本标准差', children: pct(aggregate.sample_std) },
              ]}
            />
          )}
          <Table
            rowKey="seed"
            size="small"
            pagination={false}
            scroll={{ x: 730 }}
            dataSource={stability.seeds.map((seed) => ({ seed }))}
            columns={[
              {
                title: '实验seed',
                dataIndex: 'seed',
                render: (s: number) => (
                  <>
                    {s}
                    {s === stability.primary_seed && <Tag color="blue">主协议</Tag>}
                  </>
                ),
              },
              {
                title: '固定250日 · 零成本',
                render: (_, r) => pct(rowValue(r.seed, 'finetuned-fixed', 0)),
              },
              {
                title: '滚动48组 · 零成本',
                render: (_, r) => pct(rowValue(r.seed, 'finetuned-rolling', 0)),
              },
              {
                title: '固定250日 · 每边5bp',
                render: (_, r) => pct(rowValue(r.seed, 'finetuned-fixed', 5)),
              },
              {
                title: '滚动48组 · 每边5bp',
                render: (_, r) => pct(rowValue(r.seed, 'finetuned-rolling', 5)),
              },
            ]}
          />
          <p>
            滚动版不同seed之间，平均成对买入信号分歧率{' '}
            {pct(stability.signal_disagreement['finetuned-rolling']?.mean_pairwise_flip_rate)}
            。全部seed选择相同获胜参数的月份：
            {stability.winner_stability.filter((m) => m.distinct_winners === 1).length}/9。
          </p>
          <details>
            <summary>查看每月获胜参数的seed稳定性</summary>
            <pre style={{ whiteSpace: 'pre-wrap', wordBreak: 'break-all' }}>
              {JSON.stringify(stability.winner_stability, null, 2)}
            </pre>
          </details>
        </>
      )}
    </section>
  );
}
