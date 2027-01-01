export type ExperimentState =
  | 'verified'
  | 'insufficient'
  | 'failed'
  | 'cancelled'
  | 'interrupted'
  | 'pending'
  | 'not_run'
  | 'rejected'
  | 'missing';

export type Reason = keyof typeof reasonNames;
export type DecisionStatus = 'selected' | 'rejected' | 'insufficient' | 'pending';
export type Review = { status: DecisionStatus; reason: Reason | null };
export type Conclusion = 'pending' | 'none_selected' | 'insufficient';
export type UnrunTrial = {
  trial_id: string;
  state: 'not_run' | 'rejected' | 'missing';
  reason: Reason;
};

export const stateNames: Record<ExperimentState, string> = {
  verified: '证据完整',
  insufficient: '证据不足',
  failed: '运行失败',
  cancelled: '已取消',
  interrupted: '运行中断',
  pending: '等待或运行中',
  not_run: '未执行',
  rejected: '已拒绝',
  missing: '记录缺失',
};

export const reasonNames = {
  performance: '收益未达标',
  risk: '风险超限',
  cost: '成本过高',
  capacity: '成交或容量不足',
  not_comparable: '基准或样本不可比',
  data_gap: '数据或校验证据不足',
  setup: '运行条件或配置不满足',
  duplicate: '重复试验',
  stopped: '停止或取消',
  not_planned: '暂未安排执行',
  other: '其他已知原因',
};

export const decisionNames: Record<DecisionStatus, string> = {
  selected: '最终选择',
  rejected: '落选',
  insufficient: '证据不足',
  pending: '待判断',
};

export const conclusionNames: Record<Conclusion | 'selected', string> = {
  pending: '尚未作出选择',
  none_selected: '结论为不选用',
  insufficient: '证据不足',
  selected: '已登记最终选择',
};

export const issueNames: Record<string, string> = {
  run_missing: '找不到对应运行',
  request_unavailable: '运行请求缺失或校验失败',
  revision_unavailable: '策略修订缺失或校验失败',
  study_config_differs: '运行配置与研究计划不一致',
  registered_artifact_unavailable: '已有登记的产物缺失或校验失败',
  data_gate_blocked: '运行的数据条件尚未满足',
  runtime_request_unverified: '运行副本的请求校验未通过',
  runtime_strategy_unverified: '运行副本的策略修订校验未通过',
  runtime_config_unverified: '实际生效配置校验未通过',
  runtime_environment_unverified: '引擎环境校验未通过',
  frozen_input_unverified: '冻结输入缺失或校验失败',
  daily_result_unverified: '逐日结果缺失或内容无效',
  study_data_gate_blocked: '研究的数据门槛阻止运行',
  study_data_gate_pending: '研究尚待明确数据条件',
  no_run_attached: '研究尚未关联运行',
  manual_unrun: '手动登记无运行结果的试验',
};

export const noticeNames: Record<string, string> = {
  study_data_plan_completed: '研究草稿的数据计划在启动时补全，证据以本次运行归档的计划为准。',
};

export function editableConclusion(conclusion?: {
  status: Conclusion | 'selected';
  review_status?: Conclusion;
}): Conclusion {
  return (
    conclusion?.review_status ??
    (conclusion?.status === 'none_selected' ? 'none_selected' : 'pending')
  );
}

export function parseRunIds(text: string) {
  const ids = text
    .trim()
    .split(/[\s,，、;；]+/)
    .filter(Boolean);
  if (ids.some((id) => !/^[\da-f]{32}$/.test(id))) {
    throw new Error('运行编号须为 32 位小写十六进制字符。');
  }
  if (new Set(ids).size !== ids.length) throw new Error('请去除重复的运行编号。');
  if (ids.length > 500) throw new Error('一次最多添加 500 个运行编号。');
  return ids;
}

export function validateReview(decisions: Record<string, Review>, conclusion: Conclusion) {
  const entries = Object.values(decisions);
  const selected = entries.filter((entry) => entry.status === 'selected');
  if (selected.length > 1 || (selected.length && conclusion !== 'pending')) {
    throw new Error('每组快照最多选择一项，最终选择须与组结论一致。');
  }
  if (
    entries.some(
      ({ status, reason }) => (status === 'rejected' || status === 'insufficient') && !reason,
    )
  ) {
    throw new Error('请填写落选或证据不足的原因。');
  }
}
