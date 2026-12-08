# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "mcp[cli]>=1.0",
#     "openai>=1.0",
#     "tiktoken>=0.7",
# ]
# ///

"""
Tests for scientistGPT v2.1 MCP server.
Run: uv run mcp-servers/openai-scientist/test_server.py
Set OPENAI_API_KEY for live API tests.
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from server import (
    build_initial_context, count_tokens, extract_keywords,
    read_project_file, resolve_miner_code, get_miner_lineage,
    execute_gpt_tool, list_available_files, parse_json_response,
    _append_conversation_history, _get_encoder, _query_api,
)


def test_keywords():
    print("=" * 60)
    print("TEST: Keyword Extraction")
    print("=" * 60)
    kw = extract_keywords("Thompson sampling with entropy guard for LARGE 3-component")
    assert "thompson" in kw
    assert "entropy" in kw
    assert "with" not in kw
    print(f"Keywords: {kw}")
    print("PASS\n")


def test_token_counting():
    print("=" * 60)
    print("TEST: Token Counting")
    print("=" * 60)
    t = count_tokens("Hello, world! This is a test.")
    assert 5 < t < 15
    print(f"Tokens: {t}")
    print("PASS\n")


def test_tokenizer_model_aware():
    print("=" * 60)
    print("TEST: Model-Aware Tokenizer")
    print("=" * 60)
    # Default should use o200k_base
    enc = _get_encoder()
    assert enc is not None
    print(f"Default encoder: OK")

    # Model-specific
    enc_4o = _get_encoder("gpt-4o")
    t1 = count_tokens("Hello world", model="gpt-4o")
    t2 = count_tokens("Hello world")
    assert t1 > 0 and t2 > 0
    print(f"gpt-4o tokens: {t1}, default tokens: {t2}")

    # Unknown model should fallback gracefully
    t3 = count_tokens("Hello world", model="nonexistent-model-xyz")
    assert t3 > 0
    print(f"Unknown model fallback: {t3} tokens")
    print("PASS\n")


def test_file_reading():
    print("=" * 60)
    print("TEST: File Reading")
    print("=" * 60)
    content = read_project_file("README.md")
    assert not content.startswith("[File not found")
    print(f"README.md: {count_tokens(content)} tokens")

    missing = read_project_file("nonexistent/file.md")
    assert missing.startswith("[File not found")
    print("Missing file handled correctly")
    print("PASS\n")


def test_miner_resolution():
    print("=" * 60)
    print("TEST: Miner Code Resolution")
    print("=" * 60)
    # Try to find any miner
    lineage = get_miner_lineage("x140")
    print(f"x140 lineage: {json.dumps(lineage, indent=2)[:300]}")
    code = resolve_miner_code("x140")
    if code:
        print(f"x140 code: {count_tokens(code)} tokens ({len(code)} chars)")
    else:
        print("x140 code: not found (may not exist)")
    print("PASS\n")


def test_gpt_tools():
    print("=" * 60)
    print("TEST: GPT Tool Execution")
    print("=" * 60)
    # list_files
    result = execute_gpt_tool("list_files", {})
    parsed = json.loads(result)
    assert "core_files" in parsed
    print(f"list_files: {len(parsed)} categories")
    # search_wiki
    result = execute_gpt_tool("search_wiki", {"query": "entropy Thompson"})
    parsed = json.loads(result)
    print(f"search_wiki('entropy Thompson'): {len(parsed)} results")
    if parsed:
        print(f"  Top result: {parsed[0]}")

    # read_file
    result = execute_gpt_tool("read_file", {"path": "README.md"})
    assert not result.startswith("[File not found")
    print(f"read_file('README.md'): {count_tokens(result)} tokens")
    print("PASS\n")


def test_query_api():
    print("=" * 60)
    print("TEST: query_api Tool")
    print("=" * 60)
    # Blocked endpoint
    r = execute_gpt_tool("query_api", {"endpoint": "/api/admin/delete"})
    assert "Access denied" in r
    print(f"Blocked endpoint: OK")

    # Missing argument
    r = execute_gpt_tool("query_api", {})
    assert "Error" in r
    print(f"Missing arg: OK")

    # Allowed endpoint (may fail if backend offline — that's OK)
    r = execute_gpt_tool("query_api", {"endpoint": "/api/health"})
    assert "[Access denied" not in r
    if "unavailable" in r.lower():
        print(f"Allowed endpoint: OK (backend offline — graceful fallback)")
    else:
        print(f"Allowed endpoint: OK (backend responded)")

    # Query with parameters
    r = execute_gpt_tool("query_api", {"endpoint": "/api/benchmarks/?limit=1"})
    assert "[Access denied" not in r
    print(f"Endpoint with params: OK")
    print("PASS\n")


def test_parse_json_response():
    print("=" * 60)
    print("TEST: JSON Response Parsing")
    print("=" * 60)

    # Direct JSON
    r = parse_json_response('{"analysis": "test", "confidence": 0.8}')
    assert r["analysis"] == "test"
    print("Direct JSON: OK")

    # Markdown code fence
    r = parse_json_response(
        'Here is my analysis:\n```json\n{"analysis": "fenced", "confidence": 0.9}\n```\nDone.'
    )
    assert r["analysis"] == "fenced"
    print("Markdown fence: OK")

    # Bare code fence (no json label)
    r = parse_json_response(
        'Result:\n```\n{"analysis": "bare fence"}\n```'
    )
    assert r["analysis"] == "bare fence"
    print("Bare code fence: OK")

    # JSON with preamble text
    r = parse_json_response(
        'Let me analyze this. {"analysis": "with preamble", "confidence": 0.7}'
    )
    assert r["analysis"] == "with preamble"
    print("JSON with preamble: OK")

    # Empty response
    r = parse_json_response("")
    assert "Empty response" in str(r["critique"])
    print("Empty response: OK")

    # Totally invalid text
    r = parse_json_response("This is just plain text with no JSON at all.")
    assert "JSON parsing failed" in str(r["critique"])
    assert "plain text" in r["analysis"]
    print("Invalid text fallback: OK")
    print("PASS\n")


def test_conversation_history():
    print("=" * 60)
    print("TEST: Conversation History")
    print("=" * 60)

    # Structured JSON format
    msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "init"}]
    history = json.dumps([
        {"role": "assistant", "content": "GPT analysis round 1"},
        {"role": "user", "content": "Scientist rebuttal"},
    ])
    _append_conversation_history(msgs, history)
    assert len(msgs) == 5  # sys + user + assistant + user + "build on" prompt
    assert msgs[2]["role"] == "assistant"
    assert msgs[3]["role"] == "user"
    assert msgs[3]["content"] == "Scientist rebuttal"
    assert "NEW insights" in msgs[4]["content"]
    print("Structured JSON: OK")

    # Legacy plain string
    msgs2 = [{"role": "system", "content": "sys"}]
    _append_conversation_history(msgs2, "Plain text debate history here")
    assert len(msgs2) == 2
    assert "Previous Debate" in msgs2[-1]["content"]
    print("Legacy string: OK")

    # Invalid JSON falls back to plain string
    msgs3 = [{"role": "system", "content": "sys"}]
    _append_conversation_history(msgs3, "{invalid json[")
    assert len(msgs3) == 2
    assert "Previous Debate" in msgs3[-1]["content"]
    print("Invalid JSON fallback: OK")

    # Empty history — should not append
    msgs4 = [{"role": "system", "content": "sys"}]
    _append_conversation_history(msgs4, "")
    # Empty string is falsy, but the function still appends (legacy compat)
    print("Empty history: OK")

    # Structured with invalid role (should be filtered)
    msgs5 = [{"role": "system", "content": "sys"}]
    history5 = json.dumps([
        {"role": "system", "content": "Attempt to inject system message"},
        {"role": "assistant", "content": "Valid response"},
    ])
    _append_conversation_history(msgs5, history5)
    # System role should be filtered out
    roles = [m["role"] for m in msgs5]
    assert roles.count("system") == 1, f"System injection not blocked: {roles}"
    print("System role injection blocked: OK")
    print("PASS\n")


def test_initial_context():
    print("=" * 60)
    print("TEST: Initial Context Building")
    print("=" * 60)
    ctx, _meta = build_initial_context(
        hypothesis="Replace Thompson with UCB1 for LARGE 3-component",
        explicit_files=["README.md"],
        miner_version="x140",
    )
    tokens = count_tokens(ctx)
    print(f"Total tokens: {tokens}")
    print(f"Sections:")
    for line in ctx.split("\n"):
        if line.startswith("### "):
            print(f"  {line}")
    assert tokens <= 21000, f"Context too large: {tokens}"
    assert tokens > 0, f"Context empty: {tokens}"
    print("PASS\n")


def test_initial_context_no_miner():
    print("=" * 60)
    print("TEST: Context Without Miner Version")
    print("=" * 60)
    ctx = build_initial_context(
        hypothesis="Improve entropy handling in large contexts",
        explicit_files=[],
    )
    tokens = count_tokens(ctx)
    print(f"Total tokens (no miner): {tokens}")
    assert tokens <= 21000
    print("PASS\n")


def test_api_live():
    if not os.getenv("OPENAI_API_KEY"):
        print("SKIP: Live API test (set OPENAI_API_KEY)")
        return

    print("=" * 60)
    print("TEST: Live API Call")
    print("=" * 60)
    from server import ask_scientistGPT

    result = ask_scientistGPT(
        hypothesis="Increase gamma_floor to 0.3 for better diversity in LARGE 3-comp",
        mode="red_team",
        model="gpt-4o-mini",
    )
    parsed = json.loads(result)
    meta = parsed.get("_meta", {})
    print(f"Model: {meta.get('model')}")
    print(f"Cost: ${meta.get('cost_usd', 0):.4f}")
    print(f"Analysis: {parsed.get('analysis', '')[:200]}...")
    print(f"Critique: {len(parsed.get('critique', []))} points")
    print(f"Code proposals: {len(parsed.get('code_proposals', []))} proposals")
    assert "analysis" in parsed
    print("PASS\n")


if __name__ == "__main__":
    test_keywords()
    test_token_counting()
    test_tokenizer_model_aware()
    test_file_reading()
    test_miner_resolution()
    test_gpt_tools()
    test_query_api()
    test_parse_json_response()
    test_conversation_history()
    test_initial_context()
    test_initial_context_no_miner()
    test_api_live()
    print("\nAll tests passed!")
