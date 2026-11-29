# The Brassbell Lighthouse — AI Game Master

An original, family-friendly text adventure engine where players type free-form natural language, a local OpenAI-compatible LLM (`qwen3:4b`) parses intent and narrates the story, and deterministic Python code guarantees zero rule violations.

- **Demo video**: `<ADD_UNLISTED_YOUTUBE_OR_GDRIVE_LINK_HERE>` *(see [DEMO_SCRIPT.md](DEMO_SCRIPT.md) for the 3-minute recording outline)*

---

## Quick Start (5 Commands or Fewer)

### Linux / macOS / WSL / Git Bash (`make`)
```bash
pip install -r requirements.txt
cp .env.example .env
make test
make eval
make run
```
Open **http://localhost:8000** in Chrome or Firefox.

### Windows PowerShell (without `make`)
```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
$env:MOCK_LLM="1"; python -m pytest -q
$env:MOCK_LLM="1"; python -m eval.run_eval
$env:MOCK_LLM="1"; python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```
To run against a live local Ollama server instead of mock mode, set `MOCK_LLM=0` (default in `.env.example`), pull `ollama pull qwen3:4b`, and ensure Ollama is listening at `LLM_BASE_URL=http://localhost:11434/v1`.

---

## Architecture Overview

```text
Player Input
   │
   ▼
[Parser LLM] ──(strip <think>, extract JSON, Pydantic check + 1 retry)──▶ Clarify? ──▶ Return question (state unchanged)
   │
   ▼
[RuleEngine (app/engine.py)] ◀── loads world.yaml & enforces RULES.md
   │  (executes actions sequentially; stops at first invalid action)
   ▼
[Narrator LLM] ──(receives ONLY validated ActionOutcomes + shopkeeper persona)
   │
   ▼
[SQLite Store (app/storage.py)] ──(persists state only if both LLM calls succeed)
   │
   ▼
JSON Response (/api/turn) + Web UI (/) + Turn Log (logs/turns.jsonl)
```

- **Zero LLM authority over state**: The model never edits rooms, inventory, coins, health, or flags. `RuleEngine` enforces every invariant in code and exposes `check_invariants()`.
- **Bounded prompt size**: Only the live current-room snapshot and the last 2 turns (`recent_turns[-2:]`) are sent to the parser, keeping latency flat over 60+ turns.
- **Resilient failure handling**: Every OpenAI-compatible HTTP call enforces `LLM_TIMEOUT_SECONDS` (default `25s`). Timeouts or unreachable model servers return `503 {"error": "..."}` without mutating SQLite state.

---

## Evaluation Findings

Measured with `python -m eval.run_eval` (`MOCK_LLM=1`, Windows AMD64, Python 3.10.11; output saved in [eval_results.json](eval_results.json)):

| Metric | Measured (`MOCK_LLM=1`) | Notes |
| --- | --- | --- |
| `action_accuracy` | **1.0** (62 / 62 turns) | Across 5 scripted sessions (`s1`–`s5` in `eval/sample_sessions.jsonl`) |
| `state_match` | **1.0** (62 / 62 turns) | Exact match on room, sorted inventory, health, coins, flags, status |
| `rule_violations` | **0** | Verified by `RuleEngine.check_invariants()` after every turn across samples, walkthrough, and 60-turn session |
| `walkthrough_won` | **true** | Full 23-command walkthrough in `eval/walkthrough.txt` reaches `beacon_tower` with `beacon_lit: true` |
| `latency_s.p50` / `p90` | **0.0257s** / **0.0353s** | End-to-end HTTP `/api/turn` in `MOCK_LLM=1` |
| `early_avg` vs `late_avg` (60 turns) | **0.0327s** vs **0.0243s** | Flat latency across `eval/long_session_60.jsonl` |

### Failure Types Caught & Fixed
1. **Duplicate candidate matching causing false ambiguity (2 occurrences during initial walkthrough run)**: Passing `shop_stock + all_known_items` into item matching duplicated in-stock items (`copper_key`, `prism_oil`), making `"buy copper key"` ask for clarification. Fixed by deduplicating candidate IDs while preserving order.
2. **Operator-precedence bug on `"light/ignite"` phrases (1 occurrence in code review)**: Fixed missing parentheses around `"brazier" in body or "beacon" in body`.
3. **FastAPI `422` vs `400` contract mismatch**: Added a custom `RequestValidationError` handler so malformed JSON and missing fields return HTTP `400 {"error": "..."}` as required by Section 8.

---

## Known Limitations
- **Live `qwen3:4b` run pending**: Ollama was not installed on the development machine, so `eval_results.json` reflects `MOCK_LLM=1` end-to-end execution while live LLM parsing (`<think>` stripping + JSON repair retry) was verified via mocked `AsyncMock` unit tests (`tests/test_api.py`). Run `make eval` against Ollama `qwen3:4b` to record live GPU/CPU model accuracy.
- **Screenshots & Demo Video**: Add 2–3 UI screenshots below and replace `<ADD_UNLISTED_YOUTUBE_OR_GDRIVE_LINK_HERE>` after recording your 3-minute walkthrough.
- **Local `git` CLI absent**: Commits should be recorded once `git` is available on `PATH` before creating the final submission archive.

---

## Screenshots
- *Add screenshots of: (1) Initial play screen + Keeper Status panel, (2) Shopkeeper stall + Debug panel open, (3) Win state banner.*
