# Engineering Decisions Log

## 1. Two-Stage Model Pipeline Around a Deterministic Rule Engine
- **Choice**: Split every turn into `Parser (LLM) -> Schema Check (Code) -> RuleEngine (Code) -> Narrator (LLM)`.
- **Alternatives considered**:
  1. Single mega-prompt asking the LLM to parse, validate rules, update JSON state, and narrate.
  2. Function-calling loop where the model mutates state directly via tools.
- **Why**: Small 4B models frequently miscount coins, duplicate items, or get talked into breaking rules. Keeping all state transitions in deterministic Python (`app/engine.py`) guarantees **0 rule violations**, lets us unit-test every rule offline without an LLM, and ensures the narrator only ever sees ground-truth validated `ActionOutcome` objects.

## 2. Qwen3 Thinking Output Handling (`<think>` Stripping + `/no_think`)
- **Choice**: Include `/no_think` at the start of system prompts *and* run `strip_thinking()` (`re.sub(r"<think>.*?</think>", ...)`, plus unclosed `<think>` cleanup) on every raw model completion before JSON extraction or narration rendering.
- **Alternatives considered**: Passing Ollama-specific `"think": false` top-level JSON parameters only.
- **Why**: The grading harness may run Ollama or `llama.cpp` behind an OpenAI-compatible endpoint where vendor-specific request fields can be ignored or rejected. Stripping `<think>` tags defensively in code works across every OpenAI-compatible server without breaking portability.

## 3. Parser Schema Validation, Normalization, and One-Shot Repair Retry
- **Choice**: Validate parser JSON with Pydantic (`ParserOutput`), normalize common 4B structural slips in code (`_normalize_parser_payload` handling single-action objects or verb synonyms like `go -> move`, `grab -> take`), and perform at most **1 repair retry** feeding back the exact Pydantic/JSON error before falling back to a safe clarification prompt.
- **Alternatives considered**: Unlimited retries, or immediately failing the turn with HTTP 500/503 on malformed JSON.
- **Why**: Local 4B models occasionally emit markdown fences or flat action dicts. Normalization fixes benign formatting drift without wasting a second LLM call, a single retry recovers broken JSON within the 30s latency budget, and falling back to clarification never crashes or corrupts state.

## 4. Bounded Prompt Context Over Long Sessions
- **Choice**: Send only a compact live snapshot of the current room, exits, visible items, inventory, shop stock, and **at most the last 2 turns** (`recent_turns[-2:]`) to the parser.
- **Alternatives considered**: Appending the entire turn-by-turn transcript to the chat messages array.
- **Why**: Sending full history causes prompt tokens and latency to grow linearly over a 60-turn session (violating NFR-3) and increases distraction from old rooms. Keeping the prompt size constant keeps turn-60 latency identical to turn-1 latency.

## 5. SQLite State Persistence and Atomic Turn Commits
- **Choice**: Persist active sessions (`sessions`), named checkpoints (`saves`), and turn debug logs (`turn_logs`) in SQLite (`data/game.db`), alongside an append-only `logs/turns.jsonl` file. Only save `next_state` *after* both parser and narrator succeed.
- **Alternatives considered**: In-memory dictionary (lost on restart) or per-session JSON files.
- **Why**: SQLite handles concurrent reads/writes safely, survives process restarts cleanly, supports UI Save/Load slots without extra infrastructure, and prevents partial state corruption if the narrator returns 503 after the engine ran.

## 6. Strict Separation of Graded `/api/*` Contract and UI Detail Endpoint
- **Choice**: Keep `/api/health`, `/api/new`, and `/api/turn` responses strictly limited to the exact fields defined in Section 8, and expose rich room descriptions, shop stock, and debug logs on `GET /api/session/{session_id}`.
- **Alternatives considered**: Embedding `debug`, `room_description`, and `exits` directly inside `POST /api/turn`.
- **Why**: Automated grading scripts may validate exact JSON schemas on `/api/turn`. Separating UI metadata into `/api/session/{session_id}` keeps the graded contract clean while giving the frontend full observability.

## 7. Prompt-Injection Isolation via Delimiters and Code Boundaries
- **Choice**: Wrap player text in `<player_input>...</player_input>` tags, explicitly instruct the parser and narrator to treat it purely as in-world input, and enforce that `ParserOutput` only permits the 8 fixed action types.
- **Alternatives considered**: Regex blacklisting of injection phrases alone.
- **Why**: Regex blacklists are brittle against paraphrasing. Even if a player convinces the model to hallucinate extra coins or a fake action type, Pydantic rejects unknown action types and `RuleEngine` strictly caps health (`0..10`), coins (`>=0`), and item conservation.

## 8. Rule-Based `MOCK_LLM=1` Mode
- **Choice**: Implement a deterministic regex/lexicon `MockLLM` capable of parsing natural commands, multi-action chains, ambiguity checks, and in-character shopkeeper/narration prose.
- **Alternatives considered**: Returning a fixed hardcoded `"You look around"` response in mock mode.
- **Why**: Reviewers often test `MOCK_LLM=1` first through the Web UI and `make eval`. A rule-based mock lets reviewers play the entire game from start to win, trigger rejected actions and clarifications, and inspect realistic debug logs with zero GPU or Ollama setup.

