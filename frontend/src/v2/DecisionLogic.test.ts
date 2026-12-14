import { describe, expect, test } from 'vitest';
import {
  DEFAULT_BUDGETS,
  asOfMetrics,
  budgetToPercent,
  closingPositions,
  daysUpTo,
  defaultDate,
  drawdownEpisode,
  equityCurve,
  fillStatusLabel,
  fillsForSignal,
  findDay,
  formatDrawdown,
  formatMoney,
  formatPercent,
  formatShares,
  formatSignedShares,
  hasNoSignal,
  holdingCount,
  netOrderLegs,
  nextDate,
  percentToBudget,
  plainPercent,
  previousDate,
  recentRebalances,
  riskNotes,
  shareAction,
  signalBudgetNote,
  signalTargetNote,
  signalTargets,
  stateLabel,
  unallocatedCash,
  validateBudgets,
  withinScreeningLine,
} from './DecisionLogic';
import type { Budgets, DecisionDay, Fill } from './DecisionLogic';

function day(over: Partial<DecisionDay> & { date: string }): DecisionDay {
  return {
    equity: 100000,
    cash: 100000,
    drawdown: 0,
    state: 'hold',
    issues: [],
    signals: [],
    positions: [],
    orders: [],
    fills: [],
    ...over,
  };
}
function fill(signalDate: string, symbol: string, status: Fill['status']): Fill {
  return {
    signal_date: signalDate,
    symbol,
    requested: 100,
    shares: status === 'rejected' ? 0 : status === 'partial' ? 50 : 100,
    price: status === 'rejected' ? null : 3.5,
    fee: 0.35,
    status,
    reason: status === 'rejected' ? '开盘涨停拒买' : '正常成交',
  };
}

describe('预算校验与未分配现金', () => {
  test('合法预算与合计等于 1 均通过', () => {
    expect(validateBudgets(DEFAULT_BUDGETS)).toBeNull();
    expect(validateBudgets({ rotation: 0.5, trend: 0.2, bond: 0.3 })).toBeNull();
    expect(validateBudgets({ rotation: 0, trend: 0, bond: 0 })).toBeNull();
  });

  test('越界、负数、非数字、缺项、超额合计与字符串都被拒绝且有中文原因', () => {
    expect(validateBudgets({ rotation: 1.2, trend: 0, bond: 0 })).toContain('0% 到 100%');
    expect(validateBudgets({ rotation: -0.1, trend: 0, bond: 0 })).toContain('0% 到 100%');
    expect(validateBudgets({ rotation: NaN, trend: 0, bond: 0 })).toContain('有效数字');
    expect(validateBudgets({ rotation: 0.5, trend: 0.5, bond: 0.5 })).toContain('不能超过 100%');
    expect(validateBudgets({ rotation: 0.5, bond: 0 })).toContain('缺少策略预算');
    expect(validateBudgets({ rotation: '0.5', trend: 0, bond: 0 })).toContain('有效数字');
    expect(validateBudgets(null)).toContain('对象');
  });

  test('未分配现金等于 1 减预算合计并夹紧到 0', () => {
    expect(unallocatedCash(DEFAULT_BUDGETS)).toBeCloseTo(0);
    expect(unallocatedCash({ rotation: 0.5, trend: 0, bond: 0.2 })).toBeCloseTo(0.3);
    expect(unallocatedCash({ rotation: 0.6, trend: 0.6, bond: 0 })).toBe(0);
  });

  test('百分比与小数预算可往返转换', () => {
    expect(percentToBudget(70)).toBeCloseTo(0.7);
    expect(percentToBudget(-10)).toBe(0);
    expect(percentToBudget(150)).toBe(1);
    expect(budgetToPercent(0.3)).toBe(30);
    expect(budgetToPercent(0.3333)).toBe(33.33);
  });
});

describe('展示格式化', () => {
  test('收益与回撤按小数转百分比，回撤显示为损失', () => {
    expect(formatPercent(0.1234)).toBe('+12.34%');
    expect(formatPercent(-0.05)).toBe('-5.00%');
    expect(formatPercent(0)).toBe('0.00%');
    expect(formatPercent(NaN)).toBe('—');
    expect(formatDrawdown(0.0842)).toBe('-8.42%');
  });
  test('金额与带符号份额', () => {
    expect(formatMoney(123456.7)).toBe('¥123,456.70');
    expect(formatMoney(-1234.5)).toBe('-¥1,234.50');
    expect(formatSignedShares(100)).toBe('+100');
    expect(formatSignedShares(-50)).toBe('-50');
    expect(formatSignedShares(0)).toBe('0');
  });
  test('状态与成交状态用中文标签', () => {
    expect(stateLabel('plan')).toBe('计划调仓');
    expect(stateLabel('hold')).toBe('维持持有');
    expect(stateLabel('blocked')).toBe('暂停核验');
    expect(fillStatusLabel('filled')).toBe('已成交');
    expect(fillStatusLabel('partial')).toBe('部分成交');
    expect(fillStatusLabel('rejected')).toBe('已拒绝');
  });
});

describe('按交易日查阅', () => {
  const days: DecisionDay[] = [
    day({ date: '2024-01-02', state: 'plan' }),
    day({
      date: '2024-01-03',
      fills: [fill('2024-01-02', '510300.SH', 'filled'), fill('2024-01-02', '510500.SH', 'rejected')],
    }),
    day({ date: '2024-01-04', state: 'plan', fills: [fill('2024-01-03', '511010.SH', 'partial')] }),
    day({ date: '2024-01-05', state: 'plan' }),
    day({ date: '2024-01-08', state: 'blocked', issues: ['缺少持仓行情'] }),
  ];

  test('默认日期为最后一日，可按日期查找并前后翻页', () => {
    expect(defaultDate(days)).toBe('2024-01-08');
    expect(findDay(days, '2024-01-04')?.state).toBe('plan');
    expect(findDay(days, '2099-01-01')).toBeNull();
    expect(previousDate(days, '2024-01-04')).toBe('2024-01-03');
    expect(nextDate(days, '2024-01-04')).toBe('2024-01-05');
    expect(previousDate(days, '2024-01-02')).toBe('');
    expect(nextDate(days, '2024-01-08')).toBe('');
  });

  test('下一日回执按信号日归集，拒绝留痕且不混入其它信号日', () => {
    const receipts = fillsForSignal(days, '2024-01-02');
    expect(receipts).toHaveLength(2);
    expect(receipts.map((f) => f.status)).toEqual(['filled', 'rejected']);
    expect(receipts.every((f) => f.signal_date === '2024-01-02')).toBe(true);
    expect(fillsForSignal(days, '2024-01-03')).toEqual([fill('2024-01-03', '511010.SH', 'partial')]);
    expect(fillsForSignal(days, '2024-01-06')).toEqual([]);
  });

  test('最近调仓按日期倒序且受条数限制', () => {
    expect(recentRebalances(days, 2).map((d) => d.date)).toEqual(['2024-01-05', '2024-01-04']);
    expect(recentRebalances(days, 10).map((d) => d.date)).toEqual([
      '2024-01-05',
      '2024-01-04',
      '2024-01-02',
    ]);
    expect(recentRebalances(days, 0)).toEqual([]);
  });

  test('资金曲线保留日期、权益与回撤', () => {
    expect(equityCurve(days)[0]).toMatchObject({ date: '2024-01-02', equity: 100000, drawdown: 0 });
    expect(equityCurve(days)).toHaveLength(days.length);
  });
});

describe('关键风险与无信号', () => {
  test('数据质量问题作为风险项返回副本，无信号可单独识别', () => {
    const blocked = day({
      date: '2024-01-08',
      state: 'blocked',
      issues: ['停牌', '缺少持仓行情'],
    });
    const notes = riskNotes(blocked);
    expect(notes).toEqual(['停牌', '缺少持仓行情']);
    notes.push('外部修改');
    expect(blocked.issues).toHaveLength(2);
    expect(hasNoSignal(blocked)).toBe(true);
    expect(hasNoSignal(day({ date: '2024-01-02', signals: [{ strategy: 'bond', targets: {}, reason: '退到现金' }] }))).toBe(false);
  });

  test('信号目标以代码与整数权重展示', () => {
    const text = signalTargets({
      strategy: 'rotation',
      targets: { '510300.SH': 0.7, '510500.SH': 0.3 },
      reason: '轮动',
    });
    expect(text).toBe('510300.SH 70%、510500.SH 30%');
  });
});

describe('预算表单边界', () => {
  test('缺省预算与服务端预算结构一致，可安全传给 POST', () => {
    const budgets: Budgets = { ...DEFAULT_BUDGETS };
    expect(Object.keys(budgets).sort()).toEqual(['bond', 'rotation', 'trend']);
    expect(validateBudgets(budgets)).toBeNull();
  });
});

// Time-series regression: selecting a historical signal date must not leak
// later equity, fills, fees or screening conclusions into the view.
const series: DecisionDay[] = [
  day({
    date: '2024-01-02',
    equity: 100000,
    state: 'plan',
    orders: [{ symbol: '510300.SH', shares: 100, reason: '买入' }],
  }),
  day({
    date: '2024-01-03',
    equity: 101000,
    fills: [fill('2024-01-02', '510300.SH', 'filled')],
  }),
  day({
    date: '2024-01-04',
    equity: 98000,
    drawdown: 0.02,
    state: 'plan',
    orders: [{ symbol: '510500.SH', shares: -50, reason: '卖出' }],
    fills: [fill('2024-01-03', '510500.SH', 'rejected')],
  }),
  day({
    date: '2024-01-05',
    equity: 105000,
    state: 'plan',
    fills: [fill('2024-01-04', '511010.SH', 'partial')],
  }),
];

describe('时序回归：截止所选日的指标', () => {
  test('只保留所选日及之前的交易日', () => {
    expect(daysUpTo(series, '2024-01-03').map((d) => d.date)).toEqual(['2024-01-02', '2024-01-03']);
    expect(daysUpTo(series, '2024-01-01')).toEqual([]);
  });

  test('累计收益、回撤、费用与已成交笔数均截止所选日', () => {
    const early = asOfMetrics(series, '2024-01-03', 100000);
    expect(early.asOf).toBe('2024-01-03');
    expect(early.equity).toBe(101000);
    expect(early.total_return).toBeCloseTo(0.01);
    expect(early.max_drawdown).toBe(0);
    expect(early.fees).toBeCloseTo(0.35);
    expect(early.fill_count).toBe(1);

    const late = asOfMetrics(series, '2024-01-05', 100000);
    expect(late.asOf).toBe('2024-01-05');
    expect(late.total_return).toBeCloseTo(0.05);
    expect(late.max_drawdown).toBeCloseTo(0.02);
    expect(late.fees).toBeCloseTo(1.05);
    // One filled + one partial; the rejected fill leaves a trace but is not a completed trade.
    expect(late.fill_count).toBe(2);
  });

  test('未来回执不会进入所选日的指标，即使它稍后确实发生', () => {
    expect(fillsForSignal(series, '2024-01-04')).toHaveLength(1);
    const asOf = asOfMetrics(series, '2024-01-04', 100000);
    expect(asOf.fill_count).toBe(1);
    expect(asOf.fees).toBeCloseTo(0.7);
    expect(asOf.total_return).toBeCloseTo(-0.02);
  });

  test('日期落在两个交易日之间时取最后一个不晚于它的交易日', () => {
    const asOf = asOfMetrics(series, '2024-01-03T23:59', 100000);
    expect(asOf.asOf).toBe('2024-01-03');
    expect(asOf.equity).toBe(101000);
  });

  test('最近调仓只列所选日及之前，未来调仓日不提前出现', () => {
    expect(recentRebalances(series, 10, '2024-01-03').map((d) => d.date)).toEqual(['2024-01-02']);
    expect(recentRebalances(series, 10, '2024-01-05').map((d) => d.date)).toEqual([
      '2024-01-05',
      '2024-01-04',
      '2024-01-02',
    ]);
  });
});

describe('持仓与动作的份额展示', () => {
  test('真实持仓份额不加正号，订单增减保留符号', () => {
    expect(formatShares(100)).toBe('100');
    expect(formatShares(-50)).toBe('-50');
    expect(formatSignedShares(100)).toBe('+100');
    expect(formatSignedShares(-50)).toBe('-50');
  });

  test('份额对应清晰的中文动作', () => {
    expect(shareAction(100)).toBe('买入');
    expect(shareAction(-50)).toBe('卖出');
    expect(shareAction(0)).toBe('—');
  });
});

describe('操作摘要口径', () => {
  const position = (symbol: string, shares: number): DecisionDay['positions'][number] => ({
    symbol,
    shares,
    weight: 0,
    target: 0,
    parts: {},
  });

  test('期末保留退到现金但未卖完的持仓，也展示尚未买入的正目标', () => {
    const held = { ...position('510300.SH', 100), weight: 0.004 };
    const pending = { ...position('510500.SH', 0), target: 0.56 };
    const last = day({ date: '2026-11-19', positions: [held, pending, position('511010.SH', 0)] });
    expect(closingPositions(last)).toEqual([held, pending]);
    expect(closingPositions(null)).toEqual([]);
  });

  test('持仓数量只计正份额，且按方向合并净买卖后展示份额', () => {
    // First build day: orders exist but every holding is still a pending buy.
    expect(holdingCount([position('510300.SH', 0), position('510500.SH', 0)])).toBe(0);
    expect(holdingCount([position('510300.SH', 100), position('510500.SH', 0)])).toBe(1);

    const legs = netOrderLegs([
      { symbol: '510300.SH', shares: 100, reason: '买入' },
      { symbol: '510300.SH', shares: -40, reason: '卖出' },
      { symbol: '510500.SH', shares: -50, reason: '卖出' },
    ]);
    expect(legs.buys).toEqual([{ symbol: '510300.SH', shares: 60 }]);
    expect(legs.sells).toEqual([{ symbol: '510500.SH', shares: -50 }]);
  });

  test('子策略预算与目标写明仅观察、退到现金及本策略内占比', () => {
    expect(signalBudgetNote(0)).toContain('仅观察');
    expect(signalBudgetNote(0.7)).toContain('本策略预算 70%');
    expect(signalTargetNote({})).toBe('退到现金');
    expect(signalTargetNote({ '510300.SH': 0.6, '510500.SH': 0.4 })).toBe(
      '510300.SH 占本策略 60%；510500.SH 占本策略 40%',
    );
  });
});

describe('组合页历史回撤筛选', () => {
  test('用收盘净值计算峰值到谷底的日期与损失金额', () => {
    const days = [
      day({ date: '2024-01-02', equity: 100000 }),
      day({ date: '2024-01-03', equity: 110000 }),
      day({ date: '2024-01-04', equity: 90000 }),
      day({ date: '2024-01-05', equity: 95000 }),
    ];
    expect(drawdownEpisode(days)).toEqual({
      peakDate: '2024-01-03',
      troughDate: '2024-01-04',
      peakEquity: 110000,
      troughEquity: 90000,
      loss: 20000,
      relative: 20000 / 110000,
    });
  });

  test('按相对跌幅选区间：100→80→200→170 取第一段 20%/20 而非 15%/30', () => {
    const days = [
      day({ date: '2024-01-02', equity: 100 }),
      day({ date: '2024-01-03', equity: 80 }),
      day({ date: '2024-01-04', equity: 200 }),
      day({ date: '2024-01-05', equity: 170 }),
    ];
    const episode = drawdownEpisode(days);
    expect(episode.relative).toBeCloseTo(0.2);
    expect(episode.loss).toBe(20);
    expect(episode.peakDate).toBe('2024-01-02');
    expect(episode.troughDate).toBe('2024-01-03');
  });

  test('峰值相同或比率并列时取首次出现的区间', () => {
    const days = [
      day({ date: '2024-01-02', equity: 100 }),
      day({ date: '2024-01-03', equity: 80 }),
      day({ date: '2024-01-04', equity: 100 }),
      day({ date: '2024-01-05', equity: 80 }),
    ];
    const episode = drawdownEpisode(days);
    expect(episode.peakDate).toBe('2024-01-02');
    expect(episode.troughDate).toBe('2024-01-03');
    expect(episode.relative).toBeCloseTo(0.2);
  });

  test('初始、相等或单调上升的净值不产生虚假回撤', () => {
    const flat = [
      day({ date: '2024-01-02', equity: 100000 }),
      day({ date: '2024-01-03', equity: 100000 }),
    ];
    expect(drawdownEpisode(flat)).toEqual({
      peakDate: '2024-01-02',
      troughDate: '2024-01-02',
      peakEquity: 100000,
      troughEquity: 100000,
      loss: 0,
      relative: 0,
    });
    const rising = [
      day({ date: '2024-01-02', equity: 100000 }),
      day({ date: '2024-01-03', equity: 101000 }),
    ];
    expect(drawdownEpisode(rising).loss).toBe(0);
    expect(drawdownEpisode([]).loss).toBe(0);
  });

  test('筛选线比较与无加号的百分比展示', () => {
    expect(withinScreeningLine(0.19, 0.2)).toBe(true);
    expect(withinScreeningLine(0.2, 0.2)).toBe(true);
    expect(withinScreeningLine(0.21, 0.2)).toBe(false);
    expect(plainPercent(0.2)).toBe('20%');
    expect(formatPercent(0.2, 0)).toBe('+20%');
  });

  test('缺失、非有限或负值一律不在筛选线内', () => {
    expect(withinScreeningLine(undefined as unknown as number, 0.2)).toBe(false);
    expect(withinScreeningLine(null as unknown as number, 0.2)).toBe(false);
    expect(withinScreeningLine(NaN, 0.2)).toBe(false);
    expect(withinScreeningLine(Infinity, 0.2)).toBe(false);
    expect(withinScreeningLine(-0.1, 0.2)).toBe(false);
    expect(withinScreeningLine(0.1, undefined as unknown as number)).toBe(false);
    expect(withinScreeningLine(0.1, null as unknown as number)).toBe(false);
    expect(withinScreeningLine(0.1, NaN)).toBe(false);
    expect(withinScreeningLine(0.1, -0.2)).toBe(false);
  });
});
