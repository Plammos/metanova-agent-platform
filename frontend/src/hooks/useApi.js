import { useState, useEffect, useRef, useCallback } from 'react';

export function useApi(fetcher, deps = []) {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const inFlightRef = useRef(false);

    const refetch = useCallback(async () => {
        // Deduplicate concurrent calls — drop if a fetch is already in-flight
        if (inFlightRef.current) return;
        inFlightRef.current = true;
        setLoading(true);
        setError(null);
        try {
            const result = await fetcher();
            setData(result);
        } catch (err) {
            setError(err.message);
        } finally {
            setLoading(false);
            inFlightRef.current = false;
        }
    }, deps);

    useEffect(() => { refetch(); }, [refetch]);

    return { data, loading, error, refetch };
}
