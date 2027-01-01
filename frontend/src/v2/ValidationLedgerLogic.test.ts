import { describe, expect, it } from 'vitest';
import { editableConclusion, parseRunIds, validateReview } from './ValidationLedgerLogic';

describe('experiment ledger input', () => {
  const first = 'a'.repeat(32);
  const second = 'b'.repeat(32);

  it('accepts pasted workbench IDs and treats blank entry as no new runs', () => {
    expect(parseRunIds(`\n${first}， ${second}\n`)).toEqual([first, second]);
    expect(parseRunIds('  \n ')).toEqual([]);
  });

  it('rejects unknown formats and duplicate attempts before sending them', () => {
    expect(() => parseRunIds(`C:\\Downloads\\${first}`)).toThrow('32');
    expect(() => parseRunIds(`${first}\n${first}`)).toThrow('重复');
  });

  it('restores the explicit review status instead of the derived conclusion', () => {
    expect(editableConclusion({ status: 'insufficient', review_status: 'insufficient' })).toBe(
      'insufficient',
    );
    expect(editableConclusion({ status: 'insufficient', review_status: 'pending' })).toBe(
      'pending',
    );
    expect(editableConclusion({ status: 'selected', review_status: 'pending' })).toBe('pending');
    expect(editableConclusion({ status: 'none_selected' })).toBe('none_selected');
  });

  it('requires a reason for exclusion and one coherent final selection', () => {
    expect(() =>
      validateReview({ [first]: { status: 'rejected', reason: null } }, 'pending'),
    ).toThrow('原因');
    const reviews = {
      [first]: { status: 'selected', reason: null },
      [second]: { status: 'insufficient', reason: 'data_gap' },
    } as const;
    expect(() => validateReview(reviews, 'pending')).not.toThrow();
    expect(() => validateReview(reviews, 'none_selected')).toThrow('结论');
    expect(() =>
      validateReview({ ...reviews, [second]: { status: 'selected', reason: null } }, 'pending'),
    ).toThrow('一项');
  });
});
