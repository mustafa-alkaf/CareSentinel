import { describe, expect, it } from 'vitest';
import { errorMessage } from '../src/services/api';
describe('error normalization', () => {
  it('handles unknown errors safely', () =>
    expect(errorMessage('bad')).toBe('An unexpected error occurred.'));
});
