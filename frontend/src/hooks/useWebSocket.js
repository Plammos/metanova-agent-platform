import { useState, useEffect, useRef, useCallback } from 'react';

const MAX_RECONNECT_ATTEMPTS = 5;
const BASE_DELAY_MS = 1000;

export function useWebSocket(url) {
    const [data, setData] = useState(null);
    const [status, setStatus] = useState('disconnected');
    const [error, setError] = useState(null);
    const wsRef = useRef(null);
    const statusRef = useRef(status);
    const reconnectAttemptRef = useRef(0);
    const reconnectTimerRef = useRef(null);

    useEffect(() => {
        statusRef.current = status;
    }, [status]);

    const connect = useCallback(() => {
        if (!url) return;

        // Prevent duplicate connections
        if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) return;

        setStatus('connecting');
        setError(null);

        const ws = new WebSocket(url);
        wsRef.current = ws;

        ws.onopen = () => {
            setStatus('connected');
            reconnectAttemptRef.current = 0;
        };

        ws.onmessage = (event) => {
            try {
                const parsed = JSON.parse(event.data);
                setData(parsed);
                if (parsed.status === 'completed') {
                    setStatus('completed');
                }
            } catch {
                setError('Failed to parse message');
            }
        };

        ws.onerror = () => {
            setError('WebSocket connection error');
            setStatus('error');
        };

        ws.onclose = (event) => {
            if (statusRef.current === 'completed') return;

            setStatus('disconnected');

            // Reconnect if the close was not clean (code !== 1000)
            if (event.code !== 1000 && reconnectAttemptRef.current < MAX_RECONNECT_ATTEMPTS) {
                const delay = BASE_DELAY_MS * Math.pow(2, reconnectAttemptRef.current);
                reconnectAttemptRef.current += 1;
                reconnectTimerRef.current = setTimeout(() => {
                    if (statusRef.current !== 'completed') {
                        connect();
                    }
                }, delay);
            }
        };
    }, [url]);

    const disconnect = useCallback(() => {
        clearTimeout(reconnectTimerRef.current);
        reconnectAttemptRef.current = 0;
        if (wsRef.current) {
            wsRef.current.close(1000);
            wsRef.current = null;
        }
        setStatus('disconnected');
        setData(null);
    }, []);

    useEffect(() => {
        return () => {
            clearTimeout(reconnectTimerRef.current);
            if (wsRef.current) {
                wsRef.current.close();
            }
        };
    }, []);

    return { data, status, error, connect, disconnect };
}
