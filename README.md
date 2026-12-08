# MetaNova Agent Platform

> Unofficial, personal tooling. Not affiliated with, endorsed by, or maintained by MetaNova Labs or the Bittensor Foundation. "MetaNova" refers to the public Bittensor subnet (SN68) this project interacts with through its public APIs.

A personal platform that optimizes machine learning workloads on a decentralized AI network (a Bittensor subnet for molecular scoring). It collects network data, provisions rented GPU instances, runs and parses benchmarks, and is built to be operated by AI coding agents (Claude Code) through its API, under veto gates and an audit log. The agent definitions are not part of this snapshot.

This is a curated public snapshot of a private project; some operational modules were removed. See [What was removed](#what-was-removed).

## Architecture

```mermaid
flowchart LR
    UI[React dashboard] --> API[FastAPI routers]
    Agent[AI agents / MCP client] --> API
    Agent --> MCP[MCP server: openai-scientist]
    MCP -->|function calling| GPT[OpenAI model]
    MCP -->|read-only GET| API
    API --> MW[Governance middleware<br/>trace, veto gates, audit log]
    MW --> SVC[Services]
    SVC --> DB[(SQLite)]
    SVC --> GPU[GPU providers<br/>Shadeform, TensorDock]
    SVC --> SSH[SSH + Docker sandbox]
    SVC --> SRC[Blueprint API, Grafana Loki]
```

Request flow: routers validate input, services hold the business logic, clients wrap external systems (provider APIs, SSH, Grafana Loki, the public Blueprint API).

## Highlights

- **Agent governance.** `backend/app/middleware/` has a pure-ASGI trace middleware (a trace ID per request, with timing logs), veto gates (`@veto_gate("allow_provision")` and similar decorators that return 403 when a gate is closed, with gate state persisted to disk) and a provenance helper that writes actions to an audit log table. The `/api/governance` router exposes gates and the audit log. Mutating endpoints also require an API key.
- **MCP server with tool calling.** `mcp-servers/openai-scientist/` is a FastMCP server that wraps an OpenAI model as a second opinion for the lead agent. The model explores the project through function calls (`read_file`, `get_miner_info`, `list_files`, `search_wiki`, `query_api`) with a bounded number of tool rounds, a path blocklist for secrets and a GET-only whitelist for the backend API. It has red team, code architect, co-creator and divergent modes, and a `compare_miners` tool.
- **Dashboard.** React 19 + Vite app with pages for dashboard, epochs, instances, benchmarks, governance and a miner lab (runs, experiments, change log, ranking), plus WebSocket-based live benchmark monitoring.
- **Pipelines.** Epoch collection from the Blueprint API, Grafana Loki log enrichment, a benchmark pipeline (preflight, deploy, run, archive) over SSH, a log parser that extracts metrics, and a KPI engine computed when a run completes.
- **Tests and CI.** pytest-asyncio suite for the backend, Vitest for the frontend, tests for the MCP server, and GitHub Actions for lint (ruff, ESLint), the three test suites and tagged releases.

## Stack

- Backend: Python 3.11+, FastAPI, SQLAlchemy 2 (async) with aiosqlite, Alembic, Pydantic v2, httpx, Paramiko
- Frontend: React 19, Vite, React Router, Recharts, Vitest
- MCP server: `mcp` (FastMCP), `openai`, `tiktoken`
- Tooling: ruff, ESLint, pre-commit, GitHub Actions

## Running locally

Backend:

```bash
cd backend
python -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # fill in only what you need
mkdir -p data
alembic upgrade head                                  # optional, tables are also created on startup
DEBUG=true uvicorn app.main:app --reload --port 8000
```

With `DEBUG=false`, protected endpoints need `GOVERNANCE_API_KEY` set and sent as `X-API-Key`. Provisioning and benchmarks need real provider credentials; the rest of the API runs without them.

Frontend:

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

MCP server (needs `OPENAI_API_KEY`; see `.mcp.example.json` for a client config):

```bash
pip install -r mcp-servers/openai-scientist/requirements.txt
python mcp-servers/openai-scientist/server.py
```

Tests:

```bash
cd backend && pytest tests/
cd frontend && npm test
cd mcp-servers/openai-scientist && pytest test_server.py
```

The `start.ps1`, `stop.ps1` and `restart.ps1` scripts start and stop backend and frontend together on Windows (they expect a `backend/.venv`).

## Project structure

```
backend/
  app/
    middleware/   trace, veto gates, provenance (audit log)
    routers/      HTTP endpoints (benchmarks, instances, epochs, miners, governance, ...)
    services/     business logic (benchmark pipeline, instance lifecycle, log parser, KPI engine)
    clients/      Shadeform, TensorDock, SSH, Grafana Loki, Blueprint API
    models/       SQLAlchemy models
    schemas/      Pydantic schemas
  migrations/     Alembic (single initial migration in this snapshot)
  tests/
frontend/         React dashboard (src/pages, src/components, src/api)
mcp-servers/
  openai-scientist/   MCP server with OpenAI function calling
.github/          CI, release workflow, PR template, dependabot
```

## What was removed

This snapshot omits, at a high level:

- subnet submission and mining modules (on-chain registration and submission, registration timing)
- wallet handling
- third-party miner code
- internal docs and wiki, research notes, run reports and operational logs
- agent definitions

The routes, models, UI pages and tests that depended on these were removed too. As a result the miner registry and epoch winner code sources are empty or absent, so benchmark runs from stored miner versions need your own miner directories under `data/miners/`. Some tests that were already stale are adjusted or skipped. There is no Dockerfile in this snapshot; Docker is used on the remote GPU instances through the `BENCHMARK_IMAGE` setting.

## License

MIT. See [LICENSE](LICENSE).
