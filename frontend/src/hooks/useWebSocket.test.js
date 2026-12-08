import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useWebSocket } from './useWebSocket';

class MockWebSocket {
    constructor(url) {
        this.url = url;
        this.onopen = null;
        this.onmessage = null;
        this.onerror = null;
        this.onclose = null;
        this.close = vi.fn((code = 1000) => {
            if (this.onclose) this.onclose({ code });
        });
        MockWebSocket.lastInstance = this;
    }
}

describe('useWebSocket', () => {
    beforeEach(() => {
        global.WebSocket = MockWebSocket;
        MockWebSocket.lastInstance = null;
    });

    it('should start as disconnected', () => {
        const { result } = renderHook(() => useWebSocket('ws://test'));
        expect(result.current.status).toBe('disconnected');
        expect(result.current.data).toBeNull();
        expect(result.current.error).toBeNull();
    });

    it('should connect and set status to connected', () => {
        const { result } = renderHook(() => useWebSocket('ws://test'));

        act(() => {
            result.current.connect();
        });

        expect(result.current.status).toBe('connecting');

        act(() => {
            MockWebSocket.lastInstance.onopen();
        });

        expect(result.current.status).toBe('connected');
    });

    it('should parse incoming JSON messages', () => {
        const { result } = renderHook(() => useWebSocket('ws://test'));

        act(() => {
            result.current.connect();
            MockWebSocket.lastInstance.onopen();
        });

        act(() => {
            MockWebSocket.lastInstance.onmessage({
                data: JSON.stringify({ progress: 50, status: 'running' }),
            });
        });

        expect(result.current.data).toEqual({ progress: 50, status: 'running' });
    });

    it('should set status to completed when message has status=completed', () => {
        const { result } = renderHook(() => useWebSocket('ws://test'));

        act(() => {
            result.current.connect();
            MockWebSocket.lastInstance.onopen();
        });

        act(() => {
            MockWebSocket.lastInstance.onmessage({
                data: JSON.stringify({ status: 'completed', score: 0.95 }),
            });
        });

        expect(result.current.status).toBe('completed');
        expect(result.current.data.score).toBe(0.95);
    });

    it('should set error on invalid JSON', () => {
        const { result } = renderHook(() => useWebSocket('ws://test'));

        act(() => {
            result.current.connect();
            MockWebSocket.lastInstance.onopen();
        });

        act(() => {
            MockWebSocket.lastInstance.onmessage({ data: 'not-json{{{' });
        });

        expect(result.current.error).toBe('Failed to parse message');
    });

    it('should handle connection errors', () => {
        const { result } = renderHook(() => useWebSocket('ws://test'));

        act(() => {
            result.current.connect();
        });

        act(() => {
            MockWebSocket.lastInstance.onerror();
        });

        expect(result.current.status).toBe('error');
        expect(result.current.error).toBe('WebSocket connection error');
    });

    it('should disconnect and reset state', () => {
        const { result } = renderHook(() => useWebSocket('ws://test'));

        act(() => {
            result.current.connect();
            MockWebSocket.lastInstance.onopen();
        });

        expect(result.current.status).toBe('connected');

        act(() => {
            result.current.disconnect();
        });

        expect(result.current.status).toBe('disconnected');
        expect(result.current.data).toBeNull();
    });

    it('should not connect when url is falsy', () => {
        const { result } = renderHook(() => useWebSocket(null));

        act(() => {
            result.current.connect();
        });

        expect(MockWebSocket.lastInstance).toBeNull();
        expect(result.current.status).toBe('disconnected');
    });
});
