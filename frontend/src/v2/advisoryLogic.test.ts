import { describe, expect, it } from 'vitest';
import {
  advisoryLabel,
  estimateFee,
  formatMinute,
  formatNumber,
  formatPercent,
  marketLabel,
  validateExecution,
  type ExecutionDraft,
} from './advisoryLogic';

const trade: ExecutionDraft = {
  executed_at: '2026-01-30T15:26',
  side: 'BUY',
  execution_status: 'FILLED',
  symbol: '600519.SH',
  price: 100,
  shares: 100,
};

describe('advisory display and ledger rules', () => {
  it('preserves zero, missing values and Shanghai time', () => {
    expect(formatNumber(null)).toBe('—');
    expect(formatNumber(0)).toBe('0.00');
    expect(formatPercent(-4.12)).toBe('-4.12%');
    expect(formatMinute('2026-12-30T07:26:12Z')).toBe('2026-12-30 15:26');
    expect(formatMinute('2026-12-30T15:26:12')).toBe('2026-12-30 15:26');
  });
  it('distinguishes pending and suppressed signals from actual receipts', () => {
    expect(advisoryLabel('pending_run')).toBe('等待模拟回测');
    expect(advisoryLabel('suppressed')).toBe('当日已通知，本次未重发');
    expect(advisoryLabel('accepted')).toBe('已送达');
  });
  it('maps known statuses and keeps unknown server values visible', () => {
    expect(advisoryLabel('PROTECTED')).toBe('保护持仓');
    expect(advisoryLabel('PARTIAL')).toBe('部分成交');
    expect(advisoryLabel('new')).toBe('new');
    expect(marketLabel(false, true)).toBe('非交易日，不推送');
    expect(marketLabel(true, false)).toBe('交易日盘中，待收盘');
  });
  it('estimates minimum commission and date-sensitive sell stamp duty', () => {
    expect(estimateFee('BUY', 100, 100, '2026-12-30')).toBe(5);
    expect(estimateFee('SELL', 1000, 100, '2026-12-30')).toBe(80);
    expect(estimateFee('SELL', 1000, 100, '2023-08-25')).toBe(130);
    expect(estimateFee('DIVIDEND', 100, 100, '2026-12-30')).toBe(0);
    expect(estimateFee('BUY', NaN, 100, '2026-12-30')).toBe(0);
  });
  it('validates fills, skips, cash flows and malformed dates', () => {
    expect(validateExecution(trade)).toBeUndefined();
    expect(validateExecution({ ...trade, price: 0 })).toBeTruthy();
    expect(validateExecution({ ...trade, shares: 3.5 })).toBeTruthy();
    expect(validateExecution({ ...trade, fee: -1 })).toBeTruthy();
    expect(validateExecution({ ...trade, executed_at: '2026-02-30T15:26' })).toBeTruthy();
    expect(validateExecution({ ...trade, execution_status: 'SKIPPED' })).toBeUndefined();
    expect(validateExecution({ ...trade, side: 'DIVIDEND', amount: 20 })).toBeUndefined();
    expect(validateExecution({ ...trade, side: 'CASH_OUT' })).toBeTruthy();
  });
});
