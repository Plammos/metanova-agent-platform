import { describe, it, expect, vi, beforeEach } from 'vitest';
import { api, setApiKey, getApiKey } from './client';

describe('API Client', () => {
    beforeEach(() => {
        vi.restoreAllMocks();
        sessionStorage.clear();
        setApiKey('');
    });

    describe('setApiKey / getApiKey', () => {
        it('should store and retrieve API key', () => {
            setApiKey('test-key-123');
            expect(getApiKey()).toBe('test-key-123');
        });

        it('should persist key to sessionStorage', () => {
            setApiKey('persist-key');
            expect(sessionStorage.getItem('metanova_api_key')).toBe('persist-key');
        });

        it('should return empty string when no key set', () => {
            expect(getApiKey()).toBe('');
        });
    });

    describe('request()', () => {
        it('should call fetch with correct URL and headers', async () => {
            const mockResponse = { status: 'ok' };
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve(mockResponse),
            });

            const result = await api.health();

            expect(fetch).toHaveBeenCalledWith('/api/health', expect.objectContaining({
                headers: { 'Content-Type': 'application/json' },
            }));
            expect(result).toEqual(mockResponse);
        });

        it('should include X-API-Key header when key is set', async () => {
            setApiKey('my-secret-key');
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({}),
            });

            await api.health();

            expect(fetch).toHaveBeenCalledWith('/api/health', expect.objectContaining({
                headers: {
                    'Content-Type': 'application/json',
                    'X-API-Key': 'my-secret-key',
                },
            }));
        });

        it('should throw on non-ok response with detail', async () => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: false,
                status: 401,
                json: () => Promise.resolve({ detail: 'Unauthorized' }),
            });

            await expect(api.health()).rejects.toThrow('Unauthorized');
        });

        it('should throw with statusText when JSON parse fails', async () => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: false,
                status: 500,
                statusText: 'Internal Server Error',
                json: () => Promise.reject(new Error('parse fail')),
            });

            await expect(api.health()).rejects.toThrow('Internal Server Error');
        });
    });

    describe('Epochs API', () => {
        beforeEach(() => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({ items: [], count: 0 }),
            });
        });

        it('should list epochs with default pagination', async () => {
            await api.epochs.list();
            expect(fetch).toHaveBeenCalledWith(
                '/api/epochs/?skip=0&limit=50',
                expect.objectContaining({ headers: expect.any(Object) })
            );
        });

        it('should list epochs with custom pagination', async () => {
            await api.epochs.list(10, 20);
            expect(fetch).toHaveBeenCalledWith(
                '/api/epochs/?skip=10&limit=20',
                expect.any(Object)
            );
        });

        it('should get single epoch', async () => {
            await api.epochs.get(42);
            expect(fetch).toHaveBeenCalledWith('/api/epochs/42', expect.any(Object));
        });

        it('should collect epochs with POST', async () => {
            await api.epochs.collect({ epoch_number: 100 });
            expect(fetch).toHaveBeenCalledWith('/api/epochs/collect', expect.objectContaining({
                method: 'POST',
                body: JSON.stringify({ epoch_number: 100 }),
            }));
        });

        it('should delete epoch', async () => {
            await api.epochs.delete(5);
            expect(fetch).toHaveBeenCalledWith('/api/epochs/5', expect.objectContaining({
                method: 'DELETE',
            }));
        });
    });

    describe('Instances API', () => {
        beforeEach(() => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({}),
            });
        });

        it('should list instances', async () => {
            await api.instances.list();
            expect(fetch).toHaveBeenCalledWith('/api/instances/', expect.any(Object));
        });

        it('should provision with POST body', async () => {
            const body = { gpu_type: 'A100', region: 'us-east' };
            await api.instances.provision(body);
            expect(fetch).toHaveBeenCalledWith('/api/instances/provision', expect.objectContaining({
                method: 'POST',
                body: JSON.stringify(body),
            }));
        });

        it('should adopt with POST body', async () => {
            const body = { ip: '10.0.0.1', name: 'test-node' };
            await api.instances.adopt(body);
            expect(fetch).toHaveBeenCalledWith('/api/instances/adopt', expect.objectContaining({
                method: 'POST',
                body: JSON.stringify(body),
            }));
        });

        it('should delete instance', async () => {
            await api.instances.delete(3);
            expect(fetch).toHaveBeenCalledWith('/api/instances/3', expect.objectContaining({
                method: 'DELETE',
            }));
        });

        it('should generate setupStreamUrl', () => {
            const url = api.instances.setupStreamUrl(5);
            expect(url).toBe('/api/instances/5/setup/stream');
        });

        it('should fetch instance costs', async () => {
            await api.instances.costs();
            expect(fetch).toHaveBeenCalledWith('/api/instances/costs', expect.any(Object));
        });

        it('should get credit balance', async () => {
            await api.instances.getBalance();
            expect(fetch).toHaveBeenCalledWith('/api/instances/balance', expect.any(Object));
        });

        it('should set credit balance', async () => {
            await api.instances.setBalance(50.0);
            expect(fetch).toHaveBeenCalledWith('/api/instances/balance', expect.objectContaining({
                method: 'POST',
                body: JSON.stringify({ balance: 50.0 }),
            }));
        });
    });

    describe('Benchmarks API', () => {
        beforeEach(() => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({}),
            });
        });

        it('should list benchmarks', async () => {
            await api.benchmarks.list({ skip: 0, limit: 25 });
            expect(fetch).toHaveBeenCalledWith('/api/benchmarks/?skip=0&limit=25', expect.any(Object));
        });

        it('should run benchmark with POST', async () => {
            const body = { instance_id: 1 };
            await api.benchmarks.run(body);
            expect(fetch).toHaveBeenCalledWith('/api/benchmarks/run', expect.objectContaining({
                method: 'POST',
                body: JSON.stringify(body),
            }));
        });

        it('should score a benchmark', async () => {
            await api.benchmarks.score(10, 0.95);
            expect(fetch).toHaveBeenCalledWith('/api/benchmarks/10/score?score=0.95', expect.objectContaining({
                method: 'POST',
            }));
        });

        it('should fetch logs with filters', async () => {
            await api.benchmarks.logs(1, { source: 'main', level: 'error', tail: 100 });
            const url = fetch.mock.calls[0][0];
            expect(url).toContain('/api/benchmarks/1/logs');
            expect(url).toContain('source=main');
            expect(url).toContain('level=error');
            expect(url).toContain('tail=100');
        });

        it('should batch delete', async () => {
            await api.benchmarks.deleteBatch([1, 2, 3]);
            expect(fetch).toHaveBeenCalledWith('/api/benchmarks/batch', expect.objectContaining({
                method: 'DELETE',
                body: JSON.stringify([1, 2, 3]),
            }));
        });
    });

    describe('Governance API', () => {
        beforeEach(() => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({}),
            });
        });

        it('should fetch gates', async () => {
            await api.governance.gates();
            expect(fetch).toHaveBeenCalledWith('/api/governance/gates', expect.any(Object));
        });

        it('should toggle gate', async () => {
            await api.governance.toggleGate('allow_provision', false);
            expect(fetch).toHaveBeenCalledWith(
                '/api/governance/gates/allow_provision?enabled=false',
                expect.objectContaining({ method: 'POST' })
            );
        });

        it('should fetch audit log', async () => {
            await api.governance.audit(0, 20);
            expect(fetch).toHaveBeenCalledWith('/api/governance/audit?skip=0&limit=20', expect.any(Object));
        });
    });

    describe('WebSocket URL', () => {
        it('should generate ws URL for http', () => {
            const url = api.getWsUrl(42);
            expect(url).toBe('ws://localhost:5173/api/benchmarks/42/monitor');
        });
    });

    describe('Scores API', () => {
        beforeEach(() => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({}),
            });
        });

        it('should fetch score summary', async () => {
            await api.scores.summary();
            expect(fetch).toHaveBeenCalledWith('/api/scores/summary', expect.any(Object));
        });

        it('should run integrity check', async () => {
            await api.scores.integrity(5);
            expect(fetch).toHaveBeenCalledWith('/api/scores/integrity/5', expect.objectContaining({
                method: 'POST',
            }));
        });
    });

    describe('Sync API', () => {
        beforeEach(() => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({}),
            });
        });

        it('should sync blueprint', async () => {
            await api.sync.blueprint();
            expect(fetch).toHaveBeenCalledWith('/api/sync/blueprint', expect.objectContaining({
                method: 'POST',
            }));
        });
    });

    describe('collectAll', () => {
        it('should call collect/all with epoch number', async () => {
            global.fetch = vi.fn().mockResolvedValue({
                ok: true,
                json: () => Promise.resolve({}),
            });

            await api.collectAll(100);
            expect(fetch).toHaveBeenCalledWith('/api/collect/all?epoch_number=100', expect.objectContaining({
                method: 'POST',
            }));
        });
    });
});
