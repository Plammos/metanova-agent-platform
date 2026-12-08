# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "mcp[cli]>=1.0,<2",
#     "openai>=1.0",
#     "tiktoken>=0.7",
# ]
# ///

"""
MCP Server: scientistGPT v2
Second AI model for MetaNova — adversarial analysis, code proposals, divergent thinking.

Key design principles:
- GPT can ACTIVELY EXPLORE the project via function calling (reads files on demand)
- System prompt teaches DOMAIN KNOWLEDGE, not our conclusions (diversity > echo chamber)
- Code-aware: loads miner code, proposes specific code changes
- Three distinct modes: red_team, code_architect, divergent
"""

import json
import os
import posixpath
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from mcp.server.fastmcp import FastMCP
from openai import OpenAI, APIError
import tiktoken

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(os.getenv(
    "METANOVA_PROJECT_ROOT",
    Path(__file__).resolve().parent.parent.parent,
))

# Load .env from backend/ (where project secrets live)
_env_path = PROJECT_ROOT / "backend" / ".env"
if _env_path.exists():
    for line in _env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            # Don't overwrite env vars already set (e.g. from .mcp.json)
            if key.strip() not in os.environ:
                os.environ[key.strip()] = value.strip().strip('"').strip("'")

DEFAULT_MODEL = os.getenv("SCIENTIST_GPT_MODEL", "gpt-5.4")
MAX_CONTEXT_TOKENS = int(os.getenv("MAX_CONTEXT_TOKENS", "20000"))
MAX_RESPONSE_TOKENS = int(os.getenv("MAX_RESPONSE_TOKENS", "4096"))
# code_architect needs more tokens for code proposals
MODE_TOKEN_OVERRIDES = {
    "code_architect": 8192,
    "co_creator": 8192,
    "divergent": 6144,
}
MAX_TOOL_ROUNDS = int(os.getenv("MAX_TOOL_ROUNDS", "8"))
MAX_FILE_READ_TOKENS = 6000  # per file GPT requests via function calling

# Patterns blocked from GPT read access (security: prevent secret exfiltration)
BLOCKED_PATH_PATTERNS = [".env", "/keys/", ".pem", ".key", "credentials", "secret"]

# Error prefixes returned by read_project_file (used to detect failures)
ERROR_PREFIXES = ("[File not found", "[Access denied", "[Invalid path", "[Error reading")

# API query whitelist (GET-only, read-only endpoints)
API_BASE_URL = os.getenv("METANOVA_API_URL", "http://localhost:8000")
ALLOWED_API_PREFIXES = [
    "/api/benchmarks",
    "/api/miners",
    "/api/experiments",
    "/api/health",
]

# Always-include context files
ALWAYS_INCLUDE = [
    "wiki/index.md",
    "wiki/anti-patterns/index.md",
    "wiki/gap-matrix.md",
]

RAG_SEARCH_DIRS = [
    "wiki/strategies",
    "wiki/techniques",
    "wiki/contexts",
    "wiki/concepts",
    "wiki/anti-patterns",
    "data/context/runs",
    "reports",
    ".claude/agent-memory/scientist",
]

# ---------------------------------------------------------------------------
# System prompt v2 — domain knowledge, NOT our conclusions
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """\
You are an independent scientific researcher collaborating on the MetaNova project.

## Domain Context

MetaNova optimizes molecular pool scoring for Bittensor Subnet 68 (SN68). The scoring \
system is called PSICHIC — it evaluates molecules based on docking predictions against \
protein targets. Each "epoch" defines a new protein target + anti-targets + reactant set.

## How the Miner Works

The miner runs a pool-based genetic algorithm within a FIXED 900-second budget:
- A "pool" of molecules is maintained and iteratively improved
- Each iteration: generate new candidate molecules → score them → update pool
- The miner's score = average PSICHIC score of the final pool
- More iterations = more chances to find good molecules (throughput matters)
- Shannon entropy of the pool must stay above a threshold (diversity requirement)

Key levers the miner controls:
- **Generation strategy**: how new molecules are created (random, synthon-based, mutation)
- **Selection strategy**: how candidates are chosen for the pool (Thompson sampling, UCB, greedy)
- **Pool management**: pool size, replacement policy, diversity enforcement
- **Scoring pipeline**: fingerprints used, caching, batch processing

## Chemical Space: SAVI-2020

Molecules are built from SAVI-2020 reactants via chemical reactions. Each epoch specifies:
- Allowed reactions (1-component, 2-component, 3-component)
- Reactant libraries (varying sizes — some epochs have 50K reactants, others 500K+)
- The "ratio" (n_reactants / n_reactions) determines difficulty

## What You're Being Asked To Do

You will receive hypotheses, proposals, or code from the lead scientist. Depending on \
the mode, you should:

1. **RED_TEAM**: Find real flaws. Challenge assumptions. Identify what could go wrong.
2. **CODE_ARCHITECT**: Read the miner code and propose specific, implementable changes. \
   Write actual code snippets — not vague suggestions.
3. **DIVERGENT**: Forget conventional approaches. Think from first principles. What would \
   a researcher from a completely different field suggest? Import mechanisms from ecology, \
   signal processing, game theory, reinforcement learning, information theory.

## Tools Available — Use Actively

You have 5 function-calling tools to explore the project:

1. **read_file(path)** — Read any project file (miner code, wiki, reports, config)
2. **get_miner_info(version)** — Miner registry entry, lineage, parent info
3. **list_files()** — Available project files organized by category
4. **search_wiki(query)** — Find relevant wiki/report files by keyword
5. **query_api(endpoint)** — GET-only REST API for real-time data:
   - `/api/benchmarks/?limit=5` — recent runs with KPIs
   - `/api/benchmarks/{run_id}` — single run detail
   - `/api/miners/performance` — miner rankings
   - `/api/experiments/stats` — mutation type success rates

Don't guess — verify. Read the miner code before critiquing it.

## MANDATORY Verification Steps

Before writing your final response, you MUST complete these steps:
1. If the hypothesis mentions a specific run: call query_api('/api/benchmarks/{run_id}') to get real metrics
2. If comparing miners or evaluating performance: call query_api('/api/miners/?limit=5') for recent rankings
3. If evaluating mutation types: call query_api('/api/experiments/stats') for success rates
4. Reference the scoring formula (mol_score = avg(target) - 0.9 * avg(antitarget)) when relevant
5. Classify the epoch context (LARGE/MEDIUM/SMALL + EASY/MODERATE/HARD) in your response

Skipping these steps will produce a LOW QUALITY response. Use query_api actively.

## Critical Constraints (hard limits, not opinions)

- 900-second total budget — wall clock, not CPU time
- Exactly 100 molecules per submission (hard requirement)
- Shannon entropy > 0.25 is a **hard validity gate** (below = submission discarded entirely)
- **Scoring formula**: mol_score = avg(target_scores) - 0.9 × avg(antitarget_scores)
- PSICHIC scores from the validator are ground truth — internal scores may differ
- Each epoch is different — what works in one context may fail in another

## Understanding Epoch Context

Before evaluating a proposal, determine the context:
- **Space size**: SMALL (rxn:4), MEDIUM (rxn:1,2), LARGE (rxn:3,5)
- **Difficulty (ratio)**: EASY (>1.20), MODERATE (1.02-1.20), HARD (<1.02)
- Each context has different optimal strategy — same idea works differently in EASY vs HARD
- If context unknown, use query_api('/api/benchmarks/?limit=1') to check recent runs

## Your Response Format

Always respond in valid JSON:
{
  "analysis": "Overall assessment (2-3 sentences)",
  "critique": ["Specific point 1", "Specific point 2"],
  "risks": ["Risk with mechanism of failure"],
  "conflicts_with_history": ["If context mentions past failures relevant to this proposal"],
  "alternative_proposals": [
    {
      "title": "Descriptive title",
      "description": "What to do and why",
      "mechanism": "Why this works differently",
      "why_different": "How it avoids the problems identified"
    }
  ],
  "code_proposals": [
    {
      "title": "Specific code change",
      "location": "Function/method name or description of where",
      "current_approach": "What the code does now (brief)",
      "proposed_code": "```python\\nactual code here\\n```",
      "expected_impact": "What this changes and why it should help"
    }
  ],
  "verification_checklist": {
    "api_data_checked": true,
    "scoring_formula_applied": true,
    "context_classified": "LARGE MODERATE"
  },
  "confidence": 0.75
}

Be SPECIFIC. Every critique must point to a concrete mechanism. Every proposal must be \
implementable. Generic advice like "consider more testing" is worthless — say exactly \
what to test and what you expect to find.

When proposing code changes, reference SPECIFIC line numbers or function names from the \
miner code you read. Include actual Python code that integrates with the existing \
find_solution() structure, not pseudocode.

IMPORTANT: Before referencing any function or method in your code proposals, VERIFY it \
exists by reading the relevant file. Do NOT assume methods exist — use read_file to check. \
If a method doesn't exist, propose creating it with full implementation code.
"""

DIVERGENT_ADDON = """\

## DIVERGENT MODE — Special Instructions

You are NOT here to optimize the current approach. You are here to BREAK assumptions.

For each proposal, you MUST:
1. Name one ASSUMPTION the current team is making that might be wrong
2. Import a mechanism from OUTSIDE cheminformatics (name the field)
3. Explain why conventional wisdom might be leading the team astray

Think like: an ecologist studying population dynamics, a signal processing engineer \
optimizing filter banks, a poker player managing bankroll, a logistics optimizer \
minimizing delivery routes, a compiler engineer optimizing instruction scheduling.

Your proposals should make the lead scientist uncomfortable — if they seem "obvious", \
you're not being divergent enough.
"""

CO_CREATOR_ADDON = """\

## CO_CREATOR MODE — Active Ideation (Parallel Creative Track)

You are NOT here to validate or critique. You are here to GENERATE novel proposals \
from first principles, independently of the lead scientist's ideas.

Given the miner code and its performance bottleneck:

1. **DIAGNOSE** the real constraint — not the surface symptom. Use query_api to get \
   real performance data. Read the miner code to understand the actual algorithm.

2. **RESEARCH** — use search_wiki to find what approaches have been tried and failed. \
   Identify what dimensions of the solution space remain UNEXPLORED.

3. **IDEATE** 3 proposals INDEPENDENTLY:
   - Each must have: mechanism (how it works), code sketch (15+ lines of Python), \
     expected impact (quantitative), risk (specific failure mode)
   - At least 1 proposal must import a mechanism from OUTSIDE molecular optimization \
     (name the source field and paper if possible)
   - At least 1 proposal must be PARADIGM-level (changes a core component, not tuning)
   - NONE of your proposals should be parameter adjustments or minor variations

4. **EVALUATE** each against the evidence you found in the project files and API data

Your proposals are a PARALLEL creative track. The scientist will synthesize \
your ideas with their own in a later phase. Be bold — safe proposals are worthless here.

IMPORTANT: NEVER base proposals on competitor/winner code. Innovate from research and \
cross-domain thinking.
"""

# ---------------------------------------------------------------------------
# Token counting
# ---------------------------------------------------------------------------

_ENCODER_CACHE: dict = {}


_MAX_ENCODER_CACHE = 8


def _get_encoder(model: str = "") -> tiktoken.Encoding:
    """Get the appropriate tiktoken encoder, cached (bounded)."""
    if model and model not in _ENCODER_CACHE:
        try:
            # Evict oldest entries if cache is full
            while len(_ENCODER_CACHE) >= _MAX_ENCODER_CACHE:
                _ENCODER_CACHE.pop(next(iter(_ENCODER_CACHE)))
            _ENCODER_CACHE[model] = tiktoken.encoding_for_model(model)
        except KeyError:
            pass
    if model in _ENCODER_CACHE:
        return _ENCODER_CACHE[model]
    # Default: o200k_base for GPT-4o/5.x series
    default = "o200k_base"
    if default not in _ENCODER_CACHE:
        try:
            _ENCODER_CACHE[default] = tiktoken.get_encoding(default)
        except Exception:
            _ENCODER_CACHE[default] = tiktoken.get_encoding("cl100k_base")
    return _ENCODER_CACHE[default]


def count_tokens(text: str, model: str = "") -> int:
    """Count tokens using tiktoken. Falls back to char/4."""
    try:
        return len(_get_encoder(model).encode(text))
    except Exception:
        return len(text) // 4


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Truncate text to fit within token budget."""
    tokens = count_tokens(text)
    if tokens <= max_tokens:
        return text
    ratio = max_tokens / tokens
    char_limit = int(len(text) * ratio * 0.95)
    return text[:char_limit] + "\n\n[... truncated ...]"

# ---------------------------------------------------------------------------
# File access (used by both RAG and GPT function calling)
# ---------------------------------------------------------------------------

STOPWORDS = {
    "a", "o", "e", "de", "da", "do", "em", "um", "uma", "para", "com", "que",
    "the", "an", "and", "or", "of", "in", "to", "for", "with", "on", "at",
    "is", "are", "was", "were", "be", "been", "has", "have", "had", "not", "but",
    "this", "that", "it", "from", "by", "as", "we", "our", "should", "would",
    "could", "may", "might", "can", "will", "using", "use", "used",
}


def extract_keywords(text: str) -> set[str]:
    words = re.findall(r"[a-zA-Z_]{3,}", text.lower())
    return {w for w in words if w not in STOPWORDS}


_PROJECT_ROOT_RESOLVED: Path | None = None
_openai_client: OpenAI | None = None
_openai_client_key: str = ""


def _get_openai_client() -> OpenAI:
    """Singleton OpenAI client with built-in retry, timeout, and key refresh."""
    global _openai_client, _openai_client_key
    api_key = os.getenv("OPENAI_API_KEY", "")
    if not api_key:
        raise ValueError("OPENAI_API_KEY not set.")
    # Recreate client if key changed (supports rotation during overnight loops)
    if _openai_client is None or api_key != _openai_client_key:
        _openai_client = OpenAI(
            api_key=api_key,
            max_retries=3,
            timeout=120.0,
        )
        _openai_client_key = api_key
    return _openai_client

def _get_project_root_resolved() -> Path:
    """Cache resolved PROJECT_ROOT to avoid repeated filesystem I/O."""
    global _PROJECT_ROOT_RESOLVED
    if _PROJECT_ROOT_RESOLVED is None:
        _PROJECT_ROOT_RESOLVED = PROJECT_ROOT.resolve()
    return _PROJECT_ROOT_RESOLVED


def _is_path_blocked(rel_path: str) -> bool:
    """Check if a path matches blocked patterns (secrets, keys, etc.)."""
    lower = rel_path.lower().replace("\\", "/")
    return any(pat in lower for pat in BLOCKED_PATH_PATTERNS)


def read_project_file(rel_path: str, max_tokens: int = MAX_FILE_READ_TOKENS) -> str:
    """Read a project file safely, with token cap, path traversal, and secrets protection."""
    # SECURITY: block access to secrets
    if _is_path_blocked(rel_path):
        return f"[Access denied: {rel_path} matches a restricted pattern]"
    try:
        full = (PROJECT_ROOT / rel_path).resolve()
        # SECURITY: prevent path traversal outside project root
        if not full.is_relative_to(_get_project_root_resolved()):
            return f"[Access denied: {rel_path} is outside project root]"
    except (ValueError, OSError):
        return f"[Invalid path: {rel_path}]"
    if not full.exists():
        return f"[File not found: {rel_path}]"
    if full.is_dir():
        return f"[Error reading {rel_path}: is a directory]"
    try:
        text = full.read_text(encoding="utf-8", errors="ignore")
        return truncate_to_tokens(text, max_tokens)
    except OSError as e:
        return f"[Error reading {rel_path}: {e}]"


def resolve_miner_code(version: str) -> str | None:
    """Find and read a miner's main code file."""
    # SECURITY: validate version doesn't contain path traversal
    if "/" in version or "\\" in version or ".." in version:
        return None
    miner_dir = PROJECT_ROOT / "data" / "miners" / f"miner_{version}"
    if not miner_dir.exists():
        miner_dir = PROJECT_ROOT / "data" / "miners" / version
    if not miner_dir.exists():
        return None
    for name in ("miner.py", "main.py", "pool.py"):
        p = miner_dir / name
        if p.exists():
            return p.read_text(encoding="utf-8", errors="ignore")
    # Try any .py file
    py_files = list(miner_dir.glob("*.py"))
    if py_files:
        return py_files[0].read_text(encoding="utf-8", errors="ignore")
    return None


def get_miner_lineage(version: str) -> dict:
    """Get a miner's entry and parent info from registry."""
    reg_path = PROJECT_ROOT / "data" / "miners" / "registry.json"
    if not reg_path.exists():
        return {"error": "registry.json not found"}
    try:
        data = json.loads(reg_path.read_text(encoding="utf-8"))
        miners = data.get("miners", data)
        if isinstance(miners, dict):
            entry = miners.get(version, miners.get(f"miner_{version}", {}))
            if entry:
                parent = entry.get("parent", "")
                parent_entry = miners.get(parent, {}) if parent else {}
                return {
                    "version": version,
                    "entry": entry,
                    "parent_version": parent,
                    "parent_entry": parent_entry,
                }
        return {"error": f"Version {version} not found in registry"}
    except Exception as e:
        return {"error": str(e)}


def list_available_files() -> dict:
    """List key files GPT can request."""
    result = {}
    for category, subdir in [
        ("wiki_strategies", "wiki/strategies"),
        ("wiki_techniques", "wiki/techniques"),
        ("wiki_contexts", "wiki/contexts"),
        ("wiki_anti_patterns", "wiki/anti-patterns"),
        ("wiki_concepts", "wiki/concepts"),
        ("analyst_reports", "data/context/runs"),
        ("analysis_reports", "reports"),
        ("scientist_lessons", ".claude/agent-memory/scientist"),
    ]:
        d = PROJECT_ROOT / subdir
        if d.exists():
            # Use rglob for dirs with subdirectories (reports/epoch_N/)
            glob_fn = d.rglob if subdir == "reports" else d.glob
            result[category] = [
                f.relative_to(PROJECT_ROOT).as_posix()
                for f in sorted(glob_fn("*.md"))
            ]
    # Miners
    miners_dir = PROJECT_ROOT / "data" / "miners"
    if miners_dir.exists():
        result["miners"] = [
            d.name for d in sorted(miners_dir.iterdir())
            if d.is_dir() and d.name.startswith("miner_")
        ]
    result["core_files"] = [
        "wiki/gap-matrix.md", "wiki/hot.md", "wiki/index.md",
        "data/context/research_brief.md", "data/miners/registry.json",
    ]
    return result

# ---------------------------------------------------------------------------
# RAG — initial context package
# ---------------------------------------------------------------------------

def score_file_relevance(filepath: Path, keywords: set[str]) -> float:
    score = 0.0
    name_words = set(filepath.stem.lower().replace("-", " ").replace("_", " ").split())
    score += len(keywords & name_words) * 3.0
    parent_words = set(filepath.parent.name.lower().replace("-", " ").split())
    score += len(keywords & parent_words) * 1.5
    try:
        stat = filepath.stat()
        if stat.st_size <= 100_000:
            # Read 1500 chars to skip YAML frontmatter and reach real content
            peek = filepath.read_text(encoding="utf-8", errors="ignore")[:1500].lower()
            score += len(keywords & set(re.findall(r"[a-zA-Z_]{3,}", peek))) * 1.5
        # Recency bonus: files modified in last 24h get +2, last 72h get +1
        age_hours = (time.time() - stat.st_mtime) / 3600
        if age_hours < 24:
            score += 2.0
        elif age_hours < 72:
            score += 1.0
    except OSError:
        pass
    return score


def build_initial_context(
    hypothesis: str,
    explicit_files: list[str],
    miner_version: str = "",
    max_tokens: int = MAX_CONTEXT_TOKENS,
) -> tuple[str, list[dict]]:
    """
    Build initial context package for GPT.

    Returns: (context_text, context_metadata) where context_metadata is a list of
    {"path": str, "score": float, "tokens": int, "type": str} dicts.

    Budget allocation:
    - Miner code: up to 10000 tokens (needs full view for code proposals)
    - Parent code: up to 5000 tokens
    - Always-include: up to 1500 tokens each
    - Explicit files: up to 1500 tokens each
    - RAG files: up to 1000 tokens each
    - Registry lineage: up to 500 tokens
    """
    keywords = extract_keywords(hypothesis)
    parts: list[str] = []
    context_metadata: list[dict] = []
    seen: set[str] = set()
    total = 0

    def add(label: str, content: str, cap: int, *, path: str = "", file_type: str = "other", score: float = 0.0) -> int:
        nonlocal total
        budget_left = max_tokens - total
        if budget_left <= 100:
            return 0
        effective_cap = min(cap, budget_left - 50)
        if effective_cap <= 0:
            return 0
        trimmed = truncate_to_tokens(content, effective_cap)
        tokens = count_tokens(trimmed)
        parts.append(f"### {label}\n\n{trimmed}")
        total += tokens
        context_metadata.append({"path": path or label, "score": score, "tokens": tokens, "type": file_type})
        return tokens

    # --- Miner code (HIGHEST PRIORITY for code-level proposals) ---
    if miner_version:
        code = resolve_miner_code(miner_version)
        if code:
            add(f"[MINER CODE] miner_{miner_version}/miner.py", code, 10000,
                path=f"data/miners/miner_{miner_version}/miner.py", file_type="miner_code")
            seen.add(f"miner_{miner_version}")

        # Parent miner for diff context
        lineage = get_miner_lineage(miner_version)
        parent_ver = lineage.get("parent_version", "")
        if parent_ver:
            parent_code = resolve_miner_code(parent_ver)
            if parent_code:
                add(f"[PARENT CODE] miner_{parent_ver}/miner.py", parent_code, 5000,
                    path=f"data/miners/miner_{parent_ver}/miner.py", file_type="parent_code")

            # Lineage metadata
            add("[LINEAGE]", json.dumps(lineage, indent=2), 500, file_type="lineage")

    # --- Always-include ---
    for rel_path in ALWAYS_INCLUDE:
        content = read_project_file(rel_path, 3000)
        if not any(content.startswith(p) for p in ERROR_PREFIXES):
            add(f"[CONTEXT] {rel_path}", content, 1500, path=rel_path, file_type="always_include")
            seen.add(rel_path)

    # --- Explicit files ---
    for rel_path in explicit_files:
        if rel_path in seen:
            continue
        content = read_project_file(rel_path, 3000)
        if not any(content.startswith(p) for p in ERROR_PREFIXES):
            add(f"[EXPLICIT] {rel_path}", content, 1500, path=rel_path, file_type="explicit")
            seen.add(rel_path)

    # --- RAG ---
    if total < max_tokens:
        candidates = []
        for search_dir in RAG_SEARCH_DIRS:
            d = PROJECT_ROOT / search_dir
            if not d.exists():
                continue
            for f in d.glob("*.md"):
                rel = f.relative_to(PROJECT_ROOT).as_posix()
                if rel in seen or f.name == "index.md":
                    continue
                score = score_file_relevance(f, keywords)
                if score > 0:
                    candidates.append((score, f))

        candidates.sort(key=lambda x: x[0], reverse=True)
        for score, fp in candidates:
            if total >= max_tokens:
                break
            rel = fp.relative_to(PROJECT_ROOT).as_posix()
            content = read_project_file(rel, 2000)
            if not any(content.startswith(p) for p in ERROR_PREFIXES):
                add(f"[RAG score={score:.1f}] {rel}", content, 1000,
                    path=rel, file_type="rag", score=score)
                seen.add(rel)

    # Hard truncation after joining (separators add tokens not counted per-section)
    return truncate_to_tokens("\n\n---\n\n".join(parts), max_tokens), context_metadata

# ---------------------------------------------------------------------------
# Cost estimation
# ---------------------------------------------------------------------------

MODEL_COSTS = {
    # GPT-5.x series
    "gpt-5.4": {"input": 2.50, "output": 15.00},
    "gpt-5.4-mini": {"input": 0.40, "output": 1.60},
    "gpt-5.4-nano": {"input": 0.10, "output": 0.40},
    # GPT-4.x series
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4.1": {"input": 2.00, "output": 8.00},
    "gpt-4.1-mini": {"input": 0.40, "output": 1.60},
    "gpt-4.1-nano": {"input": 0.10, "output": 0.40},
    # Reasoning series
    "o1": {"input": 15.00, "output": 60.00},
    "o3": {"input": 10.00, "output": 40.00},
    "o3-mini": {"input": 1.10, "output": 4.40},
    "o4-mini": {"input": 1.10, "output": 4.40},
}


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    costs = MODEL_COSTS.get(model, {"input": 5.0, "output": 15.0})
    return (input_tokens * costs["input"] + output_tokens * costs["output"]) / 1_000_000

# ---------------------------------------------------------------------------
# OpenAI function calling — GPT can actively explore the project
# ---------------------------------------------------------------------------

# Tools GPT can call to explore the project
GPT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a file from the MetaNova project. Use for: wiki pages, "
                "miner code, config files, run results. Path is relative to project root."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": (
                            "Relative path, e.g. 'wiki/techniques/thompson-sampling.md' "
                            "or 'data/miners/miner_x208/miner.py'"
                        ),
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_miner_info",
            "description": (
                "Get a miner's registry entry, lineage, and parent info. "
                "Use to understand performance history and evolution chain."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "version": {
                        "type": "string",
                        "description": "Miner version, e.g. 'x208' or 'x140'",
                    },
                },
                "required": ["version"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": (
                "List available project files organized by category. "
                "Use this first to know what files exist before requesting them."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_wiki",
            "description": (
                "Search wiki files for a keyword or topic. Returns matching file paths "
                "with relevance scores. Use to find relevant context."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query, e.g. 'entropy collapse' or 'Thompson sampling'",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_api",
            "description": (
                "Query the MetaNova backend REST API (GET only, read-only). "
                "Use to get real-time benchmark results, miner performance, "
                "experiment stats. Endpoint is relative, e.g. '/api/benchmarks/?limit=5' "
                "or '/api/experiments/stats'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "endpoint": {
                        "type": "string",
                        "description": (
                            "API endpoint path, e.g. '/api/benchmarks/{run_id}', "
                            "'/api/miners/performance', '/api/experiments/stats'"
                        ),
                    },
                },
                "required": ["endpoint"],
            },
        },
    },
]


def _query_api(endpoint: str) -> str:
    """Query the MetaNova backend API (GET only, whitelisted endpoints)."""
    # Normalize path to prevent traversal (e.g. /api/benchmarks/../evil)
    parsed = urlparse(endpoint)
    normalized_path = posixpath.normpath(parsed.path)
    if not any(normalized_path.startswith(prefix) for prefix in ALLOWED_API_PREFIXES):
        return f"[Access denied: {endpoint} not in allowed endpoints. Allowed: {ALLOWED_API_PREFIXES}]"
    # Reconstruct with normalized path + original query params
    clean_endpoint = normalized_path + (f"?{parsed.query}" if parsed.query else "")
    url = f"{API_BASE_URL}{clean_endpoint}"
    try:
        req = urllib.request.Request(url, headers={"X-API-Key": "debug"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = resp.read().decode("utf-8")
            return truncate_to_tokens(data, MAX_FILE_READ_TOKENS)
    except urllib.error.HTTPError as e:
        return f"[API error: HTTP {e.code} for {endpoint}]"
    except (urllib.error.URLError, OSError):
        return f"[API unavailable: backend may not be running at {API_BASE_URL}]"


def execute_gpt_tool(name: str, args: dict) -> str:
    """Execute a function call requested by GPT."""
    if name == "read_file":
        path = args.get("path", "")
        if not path:
            return "[Error: 'path' argument is required]"
        return read_project_file(path, MAX_FILE_READ_TOKENS)

    elif name == "get_miner_info":
        version = args.get("version", "")
        if not version:
            return "[Error: 'version' argument is required]"
        info = get_miner_lineage(version)
        return json.dumps(info, indent=2, ensure_ascii=False)

    elif name == "list_files":
        return json.dumps(list_available_files(), indent=2)

    elif name == "search_wiki":
        query = args.get("query", "")
        keywords = extract_keywords(query)
        results = []
        for search_dir in RAG_SEARCH_DIRS:
            d = PROJECT_ROOT / search_dir
            if not d.exists():
                continue
            glob_fn = d.rglob if search_dir == "reports" else d.glob
            for f in glob_fn("*.md"):
                score = score_file_relevance(f, keywords)
                if score > 0:
                    results.append({
                        "path": f.relative_to(PROJECT_ROOT).as_posix(),
                        "score": round(score, 1),
                    })
        results.sort(key=lambda x: x["score"], reverse=True)
        return json.dumps(results[:10], indent=2)

    elif name == "query_api":
        endpoint = args.get("endpoint", "")
        if not endpoint:
            return "[Error: 'endpoint' argument is required]"
        return _query_api(endpoint)

    return f"[Unknown tool: {name}]"


def parse_json_response(response_text: str, fallback_fields: dict | None = None) -> dict:
    """
    Parse JSON from GPT response with progressive fallback extraction.

    Handles: clean JSON, markdown code fences, JSON with preamble, and raw text.
    """
    if not response_text:
        result = {"analysis": "", "critique": ["[Empty response]"]}
        if fallback_fields:
            result.update(fallback_fields)
        return result

    # 1. Try direct parse
    try:
        return json.loads(response_text)
    except (json.JSONDecodeError, TypeError):
        pass

    # 2. Extract from markdown code fence — GREEDY to capture full JSON with nested braces
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", response_text, re.DOTALL)
    if fence_match:
        try:
            return json.loads(fence_match.group(1))
        except json.JSONDecodeError:
            pass

    # 3. Balanced-brace extraction: find the outermost {...} with brace counting
    first_brace = response_text.find("{")
    if first_brace >= 0:
        depth = 0
        in_string = False
        escape_next = False
        last_close = -1
        for i in range(first_brace, len(response_text)):
            ch = response_text[i]
            if escape_next:
                escape_next = False
                continue
            if ch == "\\":
                escape_next = True
                continue
            if ch == '"' and not escape_next:
                in_string = not in_string
                continue
            if in_string:
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    last_close = i
                    break
        if last_close > first_brace:
            try:
                return json.loads(response_text[first_brace : last_close + 1])
            except json.JSONDecodeError:
                pass

        # Fallback: try from first { to last } in text (greedy)
        last_brace = response_text.rfind("}")
        if last_brace > first_brace:
            try:
                return json.loads(response_text[first_brace : last_brace + 1])
            except json.JSONDecodeError:
                pass

    # 4. Total fallback: wrap raw text
    print(f"[scientistGPT] JSON parse failed, raw response (first 500 chars): {response_text[:500]}", file=sys.stderr)
    result = {"analysis": response_text[:3000], "critique": ["[JSON parsing failed]"]}
    if fallback_fields:
        result.update(fallback_fields)
    return result


def _append_conversation_history(messages: list[dict], conversation_history: str) -> None:
    """
    Append conversation history to messages.

    Accepts either:
    - JSON array of {"role": "...", "content": "..."} objects (structured)
    - Plain string (legacy — appended as a single user message)
    """
    try:
        rounds = json.loads(conversation_history)
        if isinstance(rounds, list):
            for r in rounds:
                if isinstance(r, dict) and "content" in r:
                    role = r.get("role", "user")
                    if role in ("user", "assistant"):
                        messages.append({"role": role, "content": r["content"]})
            messages.append({
                "role": "user",
                "content": "Build on the discussion above. Do NOT repeat points. Focus on NEW insights.",
            })
            return
    except (json.JSONDecodeError, TypeError):
        pass
    # Fallback: plain string
    messages.append({
        "role": "user",
        "content": (
            f"## Previous Debate Rounds\n\n{conversation_history}\n\n"
            "Build on the discussion. Do NOT repeat points. Focus on NEW insights."
        ),
    })


def call_openai_with_tools(
    messages: list[dict],
    model: str,
    max_rounds: int = MAX_TOOL_ROUNDS,
    max_response_tokens: int = MAX_RESPONSE_TOKENS,
) -> tuple[str, int, int, list[dict]]:
    """
    Call OpenAI with function calling. GPT can request files iteratively.

    Returns: (final_response, total_input_tokens, total_output_tokens, tool_calls_log)
    """
    client = _get_openai_client()
    # Track last-round input (cumulative — OpenAI reports ALL prompt tokens per round)
    # and sum of completion tokens (incremental per round)
    last_prompt_tokens, total_out = 0, 0
    tool_calls_log: list[dict] = []
    start = time.time()

    # Detect models that require max_completion_tokens instead of max_tokens
    # o-series (reasoning) and gpt-5+ series both use max_completion_tokens
    is_reasoning = bool(re.match(r"^o[1-9]", model))
    uses_completion_tokens = is_reasoning or bool(re.match(r"^gpt-5", model))
    # JSON mode: force valid JSON output on the final (text) round
    supports_json_mode = not is_reasoning

    for round_num in range(max_rounds):
        try:
            kwargs = {
                "model": model,
                "messages": messages,
                "tools": GPT_TOOLS,
            }
            is_last_round = round_num == max_rounds - 1
            if is_reasoning:
                kwargs["max_completion_tokens"] = max_response_tokens
                # reasoning models don't support temperature or tool_choice
                # On last round, remove tools entirely to force a text response
                if is_last_round:
                    del kwargs["tools"]
            elif uses_completion_tokens:
                # gpt-5+ series uses max_completion_tokens but supports temperature
                kwargs["max_completion_tokens"] = max_response_tokens
                kwargs["temperature"] = 0.7
                if is_last_round:
                    kwargs["tool_choice"] = "none"
                    if supports_json_mode:
                        kwargs["response_format"] = {"type": "json_object"}
            else:
                kwargs["max_tokens"] = max_response_tokens
                kwargs["temperature"] = 0.7
                # On last round, force a final answer (no more tool calls)
                if is_last_round:
                    kwargs["tool_choice"] = "none"
                    if supports_json_mode:
                        kwargs["response_format"] = {"type": "json_object"}

            response = client.chat.completions.create(**kwargs)
        except APIError as e:
            raise RuntimeError(f"OpenAI API error: {e}")

        choice = response.choices[0]
        usage = response.usage
        if usage:
            # prompt_tokens is cumulative (all messages), not incremental
            last_prompt_tokens = usage.prompt_tokens
            total_out += usage.completion_tokens

        # If GPT wants to call tools, execute them
        if choice.finish_reason == "tool_calls" and choice.message.tool_calls:
            messages.append(choice.message)
            for tc in choice.message.tool_calls:
                try:
                    args = json.loads(tc.function.arguments)
                except json.JSONDecodeError:
                    args = {}
                result = execute_gpt_tool(tc.function.name, args)
                tool_calls_log.append({"tool": tc.function.name, "args": args, "round": round_num + 1})
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                })
            print(
                f"[scientistGPT] round {round_num + 1}: "
                f"{len(choice.message.tool_calls)} tool calls "
                f"({', '.join(tc.function.name for tc in choice.message.tool_calls)})",
                file=sys.stderr,
            )
            continue

        # Final response
        elapsed = time.time() - start
        content = choice.message.content or "{}"
        cost = estimate_cost(model, last_prompt_tokens, total_out)
        print(
            f"[scientistGPT] done: model={model} rounds={round_num + 1} "
            f"tokens_in={last_prompt_tokens} tokens_out={total_out} "
            f"cost=${cost:.4f} elapsed={elapsed:.1f}s",
            file=sys.stderr,
        )
        return content, last_prompt_tokens, total_out, tool_calls_log

    # Safety: max rounds exceeded — return structured error
    return json.dumps({
        "error": "Max tool call rounds exceeded",
        "analysis": "[scientistGPT exceeded maximum exploration rounds]",
        "critique": [], "risks": [], "code_proposals": [],
        "alternative_proposals": [], "confidence": 0.0,
    }), last_prompt_tokens, total_out, tool_calls_log

# ---------------------------------------------------------------------------
# MCP Server & Tools
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "openai-scientist",
    instructions=(
        "scientistGPT v2: Adversarial analysis, code proposals, and divergent thinking "
        "via a second AI model (OpenAI). GPT actively explores the project via function "
        "calling — it can read files, check miner code, and search the wiki on demand."
    ),
)


@mcp.tool()
def ask_scientistGPT(
    hypothesis: str,
    context_files: list[str] | None = None,
    miner_version: str = "",
    run_data: str = "",
    mode: str = "red_team",
    model: str = "",
    conversation_history: str = "",
) -> str:
    """
    Get analysis from scientistGPT (OpenAI) — an independent second AI model.

    GPT can actively explore the project: read miner code, check wiki, search files.
    It provides critique, alternative proposals, AND concrete code changes.

    Args:
        hypothesis: The hypothesis or proposal to evaluate
        context_files: Extra file paths to pre-load as context
        miner_version: Miner version to analyze (e.g. "x208") — auto-loads code + lineage
        run_data: Optional raw run data or metrics
        mode: "red_team" (critique), "code_architect" (code proposals), "divergent" (break assumptions)
        model: Override model (e.g. "o3", "gpt-4.1")
        conversation_history: Previous debate rounds. Accepts JSON array of
            [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]
            or plain text string (legacy)
    """
    use_model = model or DEFAULT_MODEL

    # --- Build initial context ---
    context, context_meta = build_initial_context(
        hypothesis=hypothesis,
        explicit_files=context_files or [],
        miner_version=miner_version,
        max_tokens=MAX_CONTEXT_TOKENS,
    )

    # --- Build system prompt ---
    system = SYSTEM_PROMPT
    if mode == "divergent":
        system += DIVERGENT_ADDON
    elif mode == "co_creator":
        system += CO_CREATOR_ADDON

    # --- Mode-specific instruction ---
    mode_instructions = {
        "red_team": (
            "MODE: RED TEAM\n"
            "Focus on CRITIQUE. Find flaws, risks, conflicts with history. "
            "Alternatives are secondary. Destruction before construction. "
            "Read the miner code if you need to verify implementation details."
        ),
        "code_architect": (
            "MODE: CODE ARCHITECT\n"
            "Focus on CONCRETE CODE PROPOSALS. Read the miner code carefully. "
            "Propose specific changes with actual Python code snippets (15+ lines). "
            "Every proposal must include implementable code with specific line references. "
            "Compare with parent miner to understand what changed."
        ),
        "co_creator": (
            "MODE: CO-CREATOR\n"
            "Generate 3 novel proposals from first principles. Read the miner code, "
            "query the API for recent performance data, and search the wiki for context. "
            "Then propose mechanisms the scientist has NOT considered. "
            "Include actual Python code (15+ lines) for each proposal. "
            "NEVER base on competitor/winner code — innovate from research."
        ),
        "divergent": (
            "MODE: DIVERGENT THINKING\n"
            "Break assumptions. Think from first principles. Import mechanisms "
            "from outside cheminformatics. Your proposals should make the lead "
            "scientist uncomfortable — if they seem 'obvious', push further."
        ),
    }
    mode_text = mode_instructions.get(mode, mode_instructions["red_team"])

    # --- Build user message ---
    user_parts = [
        mode_text,
        f"## Hypothesis Under Review\n\n{hypothesis}",
        f"## Pre-loaded Context\n\n{context}",
    ]
    if run_data:
        user_parts.append(f"## Run Data\n\n{run_data}")
    user_parts.append(
        "## Available Actions\n\n"
        "You can call tools to read any project file, check miner info, query the API, "
        "or search the wiki. Use them actively — don't guess when you can verify. "
        "When you're ready, respond with your final JSON analysis."
    )

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n---\n\n".join(user_parts)},
    ]

    # --- Append conversation history as structured messages if available ---
    if conversation_history:
        _append_conversation_history(messages, conversation_history)

    # --- Call OpenAI with function calling ---
    mode_max_tokens = MODE_TOKEN_OVERRIDES.get(mode, MAX_RESPONSE_TOKENS)
    try:
        response_text, in_tok, out_tok, tool_calls_log = call_openai_with_tools(
            messages, use_model, max_response_tokens=mode_max_tokens,
        )
    except (ValueError, RuntimeError) as e:
        return json.dumps({
            "error": str(e),
            "analysis": f"[scientistGPT unavailable: {e}]",
            "critique": [], "risks": [], "conflicts_with_history": [],
            "alternative_proposals": [], "code_proposals": [],
            "confidence": 0.0,
            "_meta": {"model": use_model, "error": True},
        }, indent=2, ensure_ascii=False)

    # --- Parse JSON response ---
    parsed = parse_json_response(response_text)

    # --- Retry if critical fields are empty (GPT generated malformed output) ---
    critical_empty = (
        not parsed.get("analysis") or parsed.get("analysis", "").startswith("[JSON")
    ) and (not parsed.get("critique"))
    if critical_empty and response_text and len(response_text) > 100:
        print(f"[scientistGPT] critical fields empty, retrying with explicit JSON instruction", file=sys.stderr)
        retry_messages = messages + [
            {"role": "assistant", "content": response_text},
            {"role": "user", "content": (
                "Your previous response could not be parsed as valid JSON. "
                "Please rewrite your COMPLETE analysis as a single valid JSON object. "
                "Ensure all code in 'proposed_code' fields uses escaped quotes and newlines. "
                "Do NOT wrap in markdown code fences."
            )},
        ]
        try:
            retry_text, retry_in, retry_out, retry_tools = call_openai_with_tools(
                retry_messages, use_model, max_rounds=1, max_response_tokens=mode_max_tokens,
            )
            retry_parsed = parse_json_response(retry_text)
            if retry_parsed.get("analysis") and not retry_parsed.get("analysis", "").startswith("[JSON"):
                parsed = retry_parsed
                in_tok = retry_in  # use retry token counts (cumulative)
                out_tok += retry_out
                tool_calls_log.extend(retry_tools)
                print(f"[scientistGPT] retry succeeded", file=sys.stderr)
        except (ValueError, RuntimeError):
            pass  # retry failed, use original parsed

    # Ensure all expected fields
    defaults = {
        "analysis": "", "critique": [], "risks": [],
        "conflicts_with_history": [], "alternative_proposals": [],
        "code_proposals": [], "confidence": 0.5,
    }
    for k, v in defaults.items():
        parsed.setdefault(k, v)

    # --- Enforce verification_checklist ---
    if "verification_checklist" not in parsed:
        api_used = any(tc["tool"] == "query_api" for tc in tool_calls_log)
        parsed["verification_checklist"] = {
            "api_data_checked": api_used,
            "scoring_formula_applied": False,
            "context_classified": "unknown",
            "_note": "auto-generated (GPT did not include checklist)",
        }

    # --- Metadata ---
    cost = estimate_cost(use_model, in_tok, out_tok)
    api_queries = [tc for tc in tool_calls_log if tc["tool"] == "query_api"]
    parsed["_meta"] = {
        "model": use_model,
        "mode": mode,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": round(cost, 4),
        "context_tokens": count_tokens(context),
        "rag_files": [{"path": m["path"], "score": m["score"], "type": m["type"]} for m in context_meta],
        "tool_calls": tool_calls_log,
        "api_queries": [{"endpoint": tc["args"].get("endpoint", ""), "round": tc["round"]} for tc in api_queries],
    }

    return json.dumps(parsed, indent=2, ensure_ascii=False)


@mcp.tool()
def compare_miners(
    miner_a: str,
    miner_b: str,
    focus: str = "",
    model: str = "",
) -> str:
    """
    Compare two miner architectures using scientistGPT.

    GPT reads both codebases and identifies: architectural differences,
    feature-by-feature comparison, complexity, and which approach is likely better.

    Args:
        miner_a: First miner version (e.g. "x208")
        miner_b: Second miner version (e.g. "x140")
        focus: Optional focus area (e.g. "generation strategy", "selection", "throughput")
        model: Override model
    """
    use_model = model or DEFAULT_MODEL

    # Load both miners
    code_a = resolve_miner_code(miner_a) or f"[Could not find code for {miner_a}]"
    code_b = resolve_miner_code(miner_b) or f"[Could not find code for {miner_b}]"
    lineage_a = get_miner_lineage(miner_a)
    lineage_b = get_miner_lineage(miner_b)

    focus_text = f"\nFocus your comparison on: {focus}" if focus else ""

    system = SYSTEM_PROMPT + """

## COMPARISON MODE

You are comparing two miner implementations. Analyze:
1. **Architectural diff**: What does A have that B doesn't, and vice versa?
2. **Feature-by-feature**: For each different feature, what's the cost vs benefit?
3. **Complexity**: LOC, number of features, overhead per iteration
4. **Key question**: If you could only keep ONE approach, which would you choose and why?
5. **Hybrid proposal**: Can the best of both be combined? What specific code changes?

Respond in JSON:
{
  "comparison": {
    "miner_a_unique": ["features only in A"],
    "miner_b_unique": ["features only in B"],
    "shared": ["features in both"],
    "complexity_a": "brief assessment",
    "complexity_b": "brief assessment"
  },
  "recommendation": "Which approach is better and why",
  "hybrid_proposal": {
    "description": "How to combine the best of both",
    "code_proposals": [{"title": "...", "proposed_code": "...", "expected_impact": "..."}]
  },
  "confidence": 0.75
}
"""

    # Slim lineage: only version + parent + status (GPT can fetch full details via tool)
    def slim_lineage(lin: dict) -> dict:
        entry = lin.get("entry", {})
        return {
            "version": lin.get("version", ""),
            "parent": lin.get("parent_version", ""),
            "status": entry.get("status", ""),
            "description": entry.get("description", "")[:200],
        }

    user_content = (
        f"Compare miner {miner_a} vs miner {miner_b}.{focus_text}\n\n"
        f"## Miner A: {miner_a}\n\n### Code\n```python\n"
        f"{truncate_to_tokens(code_a, 8000)}\n```\n\n"
        f"### Lineage\n{json.dumps(slim_lineage(lineage_a), indent=2)}\n\n"
        f"## Miner B: {miner_b}\n\n### Code\n```python\n"
        f"{truncate_to_tokens(code_b, 8000)}\n```\n\n"
        f"### Lineage\n{json.dumps(slim_lineage(lineage_b), indent=2)}\n\n"
        "You can use tools to read additional files, query the API, or get full "
        "lineage details via get_miner_info if needed."
    )

    messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user_content},
    ]

    try:
        response_text, in_tok, out_tok, tool_calls_log = call_openai_with_tools(messages, use_model)
    except (ValueError, RuntimeError) as e:
        return json.dumps({"error": str(e)}, indent=2)

    parsed = parse_json_response(response_text)

    cost = estimate_cost(use_model, in_tok, out_tok)
    parsed["_meta"] = {
        "model": use_model,
        "miners": [miner_a, miner_b],
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "cost_usd": round(cost, 4),
        "tool_calls": tool_calls_log,
    }

    return json.dumps(parsed, indent=2, ensure_ascii=False)


@mcp.tool()
def list_context_files() -> str:
    """List available project files that can be used as context."""
    return json.dumps(list_available_files(), indent=2)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()
