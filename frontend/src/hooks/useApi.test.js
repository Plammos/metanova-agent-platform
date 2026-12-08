import { describe, it, expect, vi } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { useApi } from './useApi';

describe('useApi', () => {
    it('should return loading=true initially', () => {
        const fetcher = vi.fn(() => new Promise(() => {})); // never resolves
        const { result } = renderHook(() => useApi(fetcher));

        expect(result.current.loading).toBe(true);
        expect(result.current.data).toBeNull();
        expect(result.current.error).toBeNull();
    });

    it('should set data on successful fetch', async () => {
        const mockData = { items: [1, 2, 3], count: 3 };
        const fetcher = vi.fn().mockResolvedValue(mockData);

        const { result } = renderHook(() => useApi(fetcher));

        await waitFor(() => {
            expect(result.current.loading).toBe(false);
        });

        expect(result.current.data).toEqual(mockData);
        expect(result.current.error).toBeNull();
    });

    it('should set error on failed fetch', async () => {
        const fetcher = vi.fn().mockRejectedValue(new Error('Network error'));

        const { result } = renderHook(() => useApi(fetcher));

        await waitFor(() => {
            expect(result.current.loading).toBe(false);
        });

        expect(result.current.data).toBeNull();
        expect(result.current.error).toBe('Network error');
    });

    it('should refetch when refetch() is called', async () => {
        let callCount = 0;
        const fetcher = vi.fn(() => {
            callCount++;
            return Promise.resolve({ call: callCount });
        });

        const { result } = renderHook(() => useApi(fetcher));

        await waitFor(() => {
            expect(result.current.loading).toBe(false);
        });

        expect(result.current.data).toEqual({ call: 1 });

        await result.current.refetch();

        await waitFor(() => {
            expect(result.current.data).toEqual({ call: 2 });
        });
    });

    it('should clear error on refetch', async () => {
        let shouldFail = true;
        const fetcher = vi.fn(() => {
            if (shouldFail) return Promise.reject(new Error('fail'));
            return Promise.resolve({ ok: true });
        });

        const { result } = renderHook(() => useApi(fetcher));

        await waitFor(() => {
            expect(result.current.error).toBe('fail');
        });

        shouldFail = false;
        await result.current.refetch();

        await waitFor(() => {
            expect(result.current.error).toBeNull();
            expect(result.current.data).toEqual({ ok: true });
        });
    });
});
