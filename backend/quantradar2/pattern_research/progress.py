"""UI phases follow actual coordinator work, including repeated experiment cycles."""
PHASES = [
    ('TARGET', '目标与数据', '确认目标并固定会话数据'),
    ('MATCH', '形态检索', '逐证券检索相似结果区间'),
    ('FEATURE', '假设与特征', '模型提案、特征选择与参数建议'),
    ('TRAIN', '滚动训练', '成熟标签训练与历史预测'),
    ('BACKTEST', '回测与验证', '实验反馈、退出对照与封存验证'),
    ('OUTPUT', '扫描与导出', '冻结结论、生成扫描和研究包'),
]
STAGE_INDEX = dict(TARGET=0, DATA=0, MATCH=1, MODEL=2, FEATURE=2, TRAIN=3,
                   BACKTEST=4, FEEDBACK=4, VALIDATION=4, OUTPUT=5, COMPLETE=5)


def progress(body):
    stage = body.get('stage', 'TARGET')
    status = body.get('status', 'DRAFT')
    current = STAGE_INDEX.get(stage)
    if current is None:
        current = STAGE_INDEX.get(next((r['stage'] for r in reversed(body.get('logs', []))
                                       if r['stage'] in STAGE_INDEX), 'TARGET'), 0)
    states = ['waiting'] * 6
    if body.get('matches') is not None:
        states[0] = states[1] = 'complete'
    if any(r.get('prediction') for r in body.get('rounds', [])):
        states[2] = states[3] = 'complete'
    # A new iteration revisits hypothesis/features, training, and backtest.
    if status != 'DRAFT':
        for i in range(current):
            states[i] = 'complete'
        for i in range(current + 1, 6):
            states[i] = 'waiting'
        states[current] = 'running' if status == 'RUNNING' else 'paused'
    if stage == 'COMPLETE' and status == 'SUCCEEDED':
        states = ['complete'] * 6
    elif status == 'FAILED':
        states[current] = 'failed'
    elif status == 'SUCCEEDED' and stage == 'OUTPUT':
        states[current] = 'running'
    return dict(current_index=current, steps=[dict(key=key, label=label, description=description, state=states[i])
                                              for i, (key, label, description) in enumerate(PHASES)],
                iteration=body.get('active_iteration',len(body.get('rounds', []))), iterations=body.get('config', {}).get('rounds', 0),
                detail=body.get('logs', [])[-1]['message'] if body.get('logs') else '设置目标后开始研究')
