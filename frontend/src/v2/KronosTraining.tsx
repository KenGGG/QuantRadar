import { Alert, Descriptions, Table, Tag } from 'antd';
type Epoch = {
  component: string;
  epoch: number;
  train_loss: number | null;
  validation_loss: number;
  seconds: number;
};
export type Training = {
  panel_audit?: {
    passed: boolean;
    source_files_hashed: number;
    split_stats: {
      train: { usable_stocks: number; invalid_records: number };
      validation: { usable_stocks: number; invalid_records: number };
    };
  };
  config?: {
    epochs: number;
    train_samples_per_epoch: number;
    effective_batch: number;
    precision: string;
    train_windows: number;
    validation_windows: number;
  };
  progress?: { stage: string; component?: string; epoch?: number; step?: number; steps?: number };
  evidence?: { hardware_smoke: boolean; epochs: Epoch[] };
  panel?: {
    coverage: {
      requested_stocks: number;
      readable_stocks: number;
      training_eligible_stocks: number;
      validation_eligible_stocks: number;
      errors: { symbol: string; error: string }[];
    };
    membership_checkpoints: Record<string, number>;
    policy_note: string;
    adjustment: string;
  };
  adjustment_parity?: {
    passed: boolean;
    checks: { symbol: string; rows: number; max_errors: Record<string, number> }[];
  };
  'tokenizer-selection'?: { epoch: number; validation_loss: number };
  'predictor-selection'?: { epoch: number; validation_loss: number };
};
export default function KronosTraining({ value }: { value?: Training }) {
  if (!value?.config) return null;
  const { config, progress, panel } = value;
  return (
    <section aria-label="真实微调训练证据" style={{ margin: '18px 0' }}>
      <h4>历史成分、复权与完整微调</h4>
      <Alert
        type={progress?.stage === 'complete' ? 'success' : 'info'}
        showIcon
        message={
          progress?.stage === 'complete'
            ? 'Tokenizer 与 Predictor 正式训练已完成'
            : `正式训练：${progress?.component ?? '准备数据'} · 第 ${progress?.epoch ?? 0}/${config.epochs} 轮 · ${progress?.step ?? 0}/${progress?.steps ?? 2000} 步`
        }
        description={`每个模型10轮，每轮${config.train_samples_per_epoch.toLocaleString()}个样本，有效批量${config.effective_batch}；${config.precision.toUpperCase()}混合精度训练，FP32推理。训练2010—2022，验证选模2023—2024；2025测试数据不参与权重训练。`}
      />
      {panel && (
        <>
          <p>
            <Tag color="green">大QMT本地历史成分</Tag>历史池 {panel.coverage.requested_stocks}{' '}
            只，成功构建 {panel.coverage.readable_stocks} 只；训练期有足够历史{' '}
            {panel.coverage.training_eligible_stocks} 只，验证期{' '}
            {panel.coverage.validation_eligible_stocks}{' '}
            只。2014、2020、2022、2024年检查点均为1000只。历史池包含后来退出及退市成员。
          </p>
          {value.panel_audit?.passed && (
            <p>
              <Tag color="green">面板独立核算通过</Tag>
              {value.panel_audit.source_files_hashed}
              份分割CSV哈希及窗口计数已检查。排除异常窗口后，实际训练股票
              {value.panel_audit.split_stats.train.usable_stocks}只，验证
              {value.panel_audit.split_stats.validation.usable_stocks}只；异常记录分别
              {value.panel_audit.split_stats.train.invalid_records}/
              {value.panel_audit.split_stats.validation.invalid_records}条。
            </p>
          )}
          <p>
            以各分割期末为固定前复权锚点，使用本地分红、送转及配股事实重建。异常OHLC和零量记录切断训练窗口，不把删掉记录的两侧拼接。
          </p>
          {panel.coverage.errors.length > 0 && (
            <p>
              明确排除：{panel.coverage.errors.map((e) => e.symbol).join('、')}
              ，权益事实无法通过校验。排除详情可在ZIP查看。
            </p>
          )}
          <p>
            股票池采用“训练截止前曾入选成员的历史并集 /
            验证期成员并集”。原文未披露成分池快照；该选择作为复现假设公开，不能等同原始Wind数据。训练可用窗口{' '}
            {config.train_windows.toLocaleString()}，验证{' '}
            {config.validation_windows.toLocaleString()}。
          </p>
        </>
      )}
      {value.adjustment_parity?.passed && (
        <p>
          <Tag color="green">复权对照通过</Tag>
          {value.adjustment_parity.checks.map((c) => `${c.symbol}（${c.rows}条）`).join('、')}
          ，OHLC与股数成交量均与QMT网关查询一致。原始权益字段及dr系数另行核对；价量对照共用BulletTrade复权实现，属于来源一致性核验。
        </p>
      )}
      <Descriptions
        bordered
        size="small"
        column={2}
        items={['tokenizer', 'predictor'].map((component) => {
          const selected =
            value[(component + '-selection') as 'tokenizer-selection' | 'predictor-selection'];
          return {
            key: component,
            label: component + ' 验证选模',
            children: selected
              ? `第${selected.epoch}轮 · 损失 ${selected.validation_loss.toFixed(6)}`
              : '训练中，尚无最佳权重',
          };
        })}
      />
      <Table<Epoch>
        rowKey={(r) => r.component + r.epoch}
        size="small"
        pagination={{ pageSize: 10 }}
        dataSource={value.evidence?.epochs ?? []}
        columns={[
          { title: '模型', dataIndex: 'component' },
          { title: '轮次', dataIndex: 'epoch' },
          {
            title: '训练损失',
            dataIndex: 'train_loss',
            render: (v: number | null) => v?.toFixed(6) ?? '—',
          },
          { title: '验证损失', dataIndex: 'validation_loss', render: (v: number) => v.toFixed(6) },
          { title: '用时（秒）', dataIndex: 'seconds', render: (v: number) => v.toFixed(1) },
        ]}
      />
    </section>
  );
}
