const API_BASE = '/api';

let apiKey = sessionStorage.getItem('metanova_api_key') || '';

export function setApiKey(key) {
    apiKey = key;
    sessionStorage.setItem('metanova_api_key', key);
}

export function getApiKey() {
    return apiKey;
}

async function request(path, options = {}) {
    const url = `${API_BASE}${path}`;
    const headers = { 'Content-Type': 'application/json' };
    if (apiKey) {
        headers['X-API-Key'] = apiKey;
    }
    const method = (options.method || 'GET').toUpperCase();
    const timeoutMs = options.timeout || 30000;
    const { timeout: _discard, ...restOptions } = options;
    const config = {
        headers,
        signal: AbortSignal.timeout(timeoutMs),
        ...restOptions,
    };

    const isGet = method === 'GET';
    const maxAttempts = isGet ? 2 : 1;

    for (let attempt = 1; attempt <= maxAttempts; attempt++) {
        try {
            const res = await fetch(url, config);
            if (!res.ok) {
                if (isGet && attempt < maxAttempts && res.status >= 500) {
                    await new Promise((r) => setTimeout(r, 1000));
                    continue;
                }
                const error = await res.json().catch(() => ({ detail: res.statusText }));
                throw new Error(error.detail || `API Error ${res.status}`);
            }
            return res.json();
        } catch (err) {
            if (isGet && attempt < maxAttempts && err.name !== 'AbortError') {
                await new Promise((r) => setTimeout(r, 1000));
                continue;
            }
            throw err;
        }
    }
}

async function requestText(path) {
    const headers = {};
    if (apiKey) {
        headers['X-API-Key'] = apiKey;
    }
    const res = await fetch(`${API_BASE}${path}`, { headers });
    if (!res.ok) throw new Error(`API Error ${res.status}`);
    return res.text();
}

export const api = {
    // Health
    health: () => request('/health'),

    // Epochs
    epochs: {
        list: (skip = 0, limit = 50) => request(`/epochs/?skip=${skip}&limit=${limit}`),
        get: (id) => request(`/epochs/${id}`),
        collect: (body = {}) => request('/epochs/collect', { method: 'POST', body: JSON.stringify(body) }),
        getInput: (epochNumber) => request(`/epochs/${epochNumber}/input`),
        importInputs: () => request('/epochs/import-inputs', { method: 'POST' }),
        delete: (epochNumber) => request(`/epochs/${epochNumber}`, { method: 'DELETE' }),
        importReactions: () => request('/epochs/import-reactions', { method: 'POST' }),
    },

    // Instances
    instances: {
        list: () => request('/instances/'),
        get: (id) => request(`/instances/${id}`),
        provision: (body) => request('/instances/provision', { method: 'POST', body: JSON.stringify(body), timeout: 120000 }),
        setup: (id) => request(`/instances/${id}/setup`, { method: 'POST' }),
        setupStreamUrl: (id) => `${API_BASE}/instances/${id}/setup/stream`,
        status: (id) => request(`/instances/${id}/status`),
        adopt: (body) => request('/instances/adopt', { method: 'POST', body: JSON.stringify(body) }),
        extend: (id, extraHours) => request(`/instances/${id}/extend`, {
            method: 'PATCH', body: JSON.stringify({ extra_hours: extraHours })
        }),
        delete: (id) => request(`/instances/${id}`, { method: 'DELETE' }),
        sync: () => request('/instances/sync', { method: 'POST' }),
        prune: () => request('/instances/prune', { method: 'DELETE' }),
        setupLogs: (id) => request(`/instances/${id}/setup/logs`),
        costs: () => request('/instances/costs'),
        getBalance: () => request('/instances/balance'),
        setBalance: (balance) => request('/instances/balance', { method: 'POST', body: JSON.stringify({ balance }) }),
    },

    // Benchmarks
    benchmarks: {
        list: ({ skip = 0, limit = 50, miner_version } = {}) => {
            const params = new URLSearchParams({ skip, limit });
            if (miner_version) params.set('miner_version', miner_version);
            return request(`/benchmarks/?${params}`);
        },
        get: (id) => request(`/benchmarks/${id}`),
        run: (body) => request('/benchmarks/run', { method: 'POST', body: JSON.stringify(body), timeout: 120000 }),
        preflight: (body) => request('/benchmarks/preflight', { method: 'POST', body: JSON.stringify(body) }),
        score: (id, score) => request(`/benchmarks/${id}/score?score=${score}`, { method: 'POST' }),
        validate: (id, gt) => request(`/benchmarks/${id}/validate?ground_truth=${gt}`, { method: 'POST' }),
        archive: (id) => request(`/benchmarks/${id}/archive`, { method: 'POST' }),
        stop: (id) => request(`/benchmarks/${id}/stop`, { method: 'POST' }),
        logs: (id, { source = 'all', level = 'all', tail } = {}) => {
            const params = new URLSearchParams({ source, level });
            if (tail) params.set('tail', tail);
            return request(`/benchmarks/${id}/logs?${params}`);
        },
        detail: (id, signal) => request(`/benchmarks/${id}/detail`, signal ? { signal } : {}),
        input: (id) => request(`/benchmarks/${id}/input`),
        deleteBatch: (ids) => request('/benchmarks/batch', { method: 'DELETE', body: JSON.stringify(ids) }),
        compare: (ids) => request(`/benchmarks/compare?ids=${ids.join(',')}`),
        rescore: (id, body) => request(`/benchmarks/${id}/rescore`, { method: 'POST', body: JSON.stringify(body) }),
        analyze: (id, body) => request(`/benchmarks/${id}/analyze-strategies`, { method: 'POST', body: JSON.stringify(body) }),
    },

    // Miners
    miners: {
        list: () => request('/miners/'),
        get: (name) => request(`/miners/${name}`),
        create: (body) => request('/miners/', { method: 'POST', body: JSON.stringify(body) }),
        promote: (name) => request(`/miners/${name}/promote`, { method: 'POST' }),
        updateStatus: (name, status) => request(`/miners/${name}/status?status=${status}`, { method: 'PATCH' }),
        performance: () => request('/miners/performance'),
        changelog: () => request('/miners/changelog'),
        importRegistry: () => request('/miners/import-registry', { method: 'POST' }),
        files: (name) => request(`/miners/${name}/files`),
        code: (name, filename) => requestText(`/miners/${name}/code/${filename}`),
        diff: (a, b, file) => requestText(`/miners/diff?a=${a}&b=${b}&file=${file}`),
        ranking: (epochNumber) => request(`/miners/ranking?epoch_number=${epochNumber}`),
    },

    // Scores
    scores: {
        summary: () => request('/scores/summary'),
        integrity: (runId) => request(`/scores/integrity/${runId}`, { method: 'POST' }),
    },

    // Governance
    governance: {
        gates: () => request('/governance/gates'),
        toggleGate: (name, enabled) => request(`/governance/gates/${name}?enabled=${enabled}`, { method: 'POST' }),
        audit: (skip = 0, limit = 50) => request(`/governance/audit?skip=${skip}&limit=${limit}`),
        workflowState: () => request('/governance/workflow/state'),
    },


    // Sync (Blueprint API)
    sync: {
        blueprint: () => request('/sync/blueprint', { method: 'POST' }),
        blueprintEpochs: () => request('/sync/blueprint/epochs', { method: 'POST' }),
        grafanaReactions: () => request('/sync/grafana/reactions', { method: 'POST' }),
        full: () => request('/sync/full', { method: 'POST' }),
    },

    // Experiments (Experiment Ledger)
    experiments: {
        list: (params = {}) => {
            const qs = new URLSearchParams();
            if (params.status) qs.set('status', params.status);
            if (params.mutation_type) qs.set('mutation_type', params.mutation_type);
            if (params.origin_miner) qs.set('origin_miner', params.origin_miner);
            const q = qs.toString();
            return request(`/experiments${q ? '?' + q : ''}`);
        },
        get: (id) => request(`/experiments/${id}`),
        stats: () => request('/experiments/stats'),
        create: (body) => request('/experiments', { method: 'POST', body: JSON.stringify(body) }),
        patch: (id, body) => request(`/experiments/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
    },

    // Collection
    collectAll: (epochNumber) => request(`/collect/all?epoch_number=${epochNumber || 0}`, { method: 'POST' }),

    // WebSocket
    getWsUrl: (runId) => {
        const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
        const host = window.location.host;
        const keyParam = apiKey ? `?api_key=${encodeURIComponent(apiKey)}` : '';
        return `${proto}//${host}/api/benchmarks/${runId}/monitor${keyParam}`;
    },
};
