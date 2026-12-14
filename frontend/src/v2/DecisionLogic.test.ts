import { describe, expect, test } from 'vitest';
import {
  DEFAULT_BUDGETS,
  budgetToPercent,
  defaultDate,
  equityCurve,
  fillStatusLabel,
  fillsForSignal,
  findDay,
  formatDrawdown,
  formatMoney,
  formatPercent,
  formatSignedShares,
  hasNoSignal,
  nextDate,
  percentToBudget,
  previousDate,
  recentRebalances,
  riskNotes,
  signalTargets,
  stateLabel,
  unallocatedCash,
  validateBudgets,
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
