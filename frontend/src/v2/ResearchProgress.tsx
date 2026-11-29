import { CheckOutlined, LoadingOutlined, PauseOutlined, CloseOutlined } from '@ant-design/icons';

export type Phase = {
  key: string;
  label: string;
  description: string;
  state: 'waiting' | 'running' | 'complete' | 'paused' | 'failed';
};
export type Progress = {
  current_index: number;
  steps: Phase[];
  iteration: number;
  iterations: number;
  detail: string;
};
export const draftProgress: Progress = {
  current_index: 0,
  iteration: 0,
  iterations: 0,
  detail: '选择目标股票与行情区间，点击开始后显示实际研究进度',
  steps: [
    { key: 'TARGET', label: '目标与数据', description: '确认目标并固定会话数据', state: 'waiting' },
    { key: 'MATCH', label: '形态检索', description: '逐证券检索相似结果区间', state: 'waiting' },
    {
      key: 'FEATURE',
      label: '假设与特征',
      description: '模型提案、特征选择与参数建议',
      state: 'waiting',
    },
    { key: 'TRAIN', label: '滚动训练', description: '成熟标签训练与历史预测', state: 'waiting' },
    {
      key: 'BACKTEST',
      label: '回测与验证',
      description: '实验反馈、退出对照与封存验证',
      state: 'waiting',
    },
    {
      key: 'OUTPUT',
      label: '扫描与导出',
      description: '冻结结论、生成扫描和研究包',
      state: 'waiting',
    },
  ],
};
export function PhaseIcon({ phase, index }: { phase: Phase; index: number }) {
  return phase.state === 'complete' ? (
    <CheckOutlined />
  ) : phase.state === 'running' ? (
    <LoadingOutlined spin />
  ) : phase.state === 'paused' ? (
    <PauseOutlined />
  ) : phase.state === 'failed' ? (
    <CloseOutlined />
  ) : (
    <>{index + 1}</>
  );
}
export default function ResearchProgress({ progress }: { progress: Progress }) {
  return (
    <div className="pr-steps" aria-label="实际研究执行阶段">
      {progress.steps.map((phase, i) => (
        <div
          key={phase.key}
          data-phase={phase.key}
          data-state={phase.state}
          className={phase.state}
          aria-current={phase.state === 'running' ? 'step' : undefined}
        >
          <b>
            <PhaseIcon phase={phase} index={i} />
          </b>
          <div>
            <strong>{phase.label}</strong>
            <small>{phase.description}</small>
          </div>
          {i < 5 && <i />}
        </div>
      ))}
    </div>
  );
}
