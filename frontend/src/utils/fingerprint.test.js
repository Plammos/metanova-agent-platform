import { describe, it, expect } from 'vitest';
import { compositeColor } from './fingerprint';

describe('compositeColor', () => {
    it('returns dim color for null', () => {
        expect(compositeColor(null)).toBe('rgba(255,255,255,0.2)');
    });

    it('returns green for value > 0.45', () => {
        expect(compositeColor(0.50)).toBe('#22c55e');
    });

    it('returns yellow for value between 0.30 and 0.45', () => {
        expect(compositeColor(0.35)).toBe('#eab308');
    });

    it('returns red for value < 0.30', () => {
        expect(compositeColor(0.10)).toBe('#ef4444');
    });

    it('returns red for value exactly 0.30 (not > 0.30)', () => {
        expect(compositeColor(0.30)).toBe('#ef4444');
    });

    it('returns red for 0.0', () => {
        expect(compositeColor(0.0)).toBe('#ef4444');
    });

    it('returns green for 1.0', () => {
        expect(compositeColor(1.0)).toBe('#22c55e');
    });
});
