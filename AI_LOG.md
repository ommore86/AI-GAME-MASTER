# AI Usage Log

## Tools Used
- **Antigravity (Gemini 4 Hydrogen)** — Used to scaffold the FastAPI backend, deterministic `RuleEngine`, `world.yaml` and `RULES.md` design, SQLite persistence layer, OpenAI-compatible `qwen3:4b` parser/narrator pipeline, unit/API test suite, evaluation harness, and accessible HTML/CSS/JS frontend.
- **Modern Web Guidance CLI (`modern-web-guidance`)** — Consulted for up-to-date standards on native `<dialog>` modals, accessible form labeling, `color-scheme` / `light-dark()` theming, and IME-safe `Enter`-to-submit behavior.

## Example Prompts Used
1. **Architecture & Project Scaffolding**:
   > *"Build an AI Game Master engine in Python (FastAPI + SQLite) where a local OpenAI-compatible LLM parses natural language into an 8-action JSON schema, deterministic Python code enforces every rule in RULES.md, and a second LLM call narrates only validated outcomes."*
2. **World & Walkthrough Design**:
   > *"Create an original, family-friendly 8-room coastal lighthouse world in `world.yaml` with 12 conserved items, 2 locked doors, 1 no-haggle shopkeeper, a cold-gust hazard room, and a solvable walkthrough."*
3. **Parser Resilience & Qwen3 Compatibility**:
   > *"Strip Qwen3 `<think>` blocks before JSON extraction, normalize common small-model action formatting slips, retry once with the Pydantic validation error on broken JSON, and cap prompt history to a compact state summary plus the last 2 turns."*
4. **Web UI & Accessibility**:
   > *"Implement the 2-column play/status layout with a toggleable debug panel, native `<dialog>` Save/Load modals, live elapsed timer, blocked-action markers, clarification highlights, and plain-language 503 retry banner."*

## Times the AI Was Wrong & How It Was Caught
1. **Duplicate candidate IDs in `MockLLM._match_item` (caught by `pytest`)**:
   - **What happened**: In `app/mock_llm.py`, buy-action parsing passed `list(state.shop_stock.keys()) + all_known_items` into `_match_item`. Because items in stock also existed in `all_known_items`, exact matches appeared twice (`len(exact) == 2`), falsely triggering `needs_clarification=True` on `"buy copper key"` and `"buy prism oil"`.
   - **How it was caught**: `test_save_and_load_slots_and_walkthrough_in_mock_mode` failed with `AssertionError: assert 'playing' == 'won'`. Tracing each walkthrough turn in Python immediately isolated turns 8 and 10 (`buy copper key`, `buy prism oil`), and deduplicating `candidate_ids` via `list(dict.fromkeys(candidate_ids))` fixed the issue.
2. **Operator precedence bug in `use` clause parsing (caught during review)**:
   - **What happened**: `elif cl_low.startswith(("light", "ignite")) and not m_with and "brazier" in body or "beacon" in body:` lacked parentheses around `"brazier" in body or "beacon" in body`, causing `and` to bind tighter than `or`.
   - **How it was caught & fixed**: Spotted while inspecting the walkthrough parser branch; wrapped the `or` condition in parentheses so it only triggers for `light`/`ignite` verbs.

## Time Spent
- ~2.5 hours equivalent of guided specification analysis, engine/API implementation, test/eval authoring, UI building, and verification.

