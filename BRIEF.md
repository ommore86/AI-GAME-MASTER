# Product Brief — The Brassbell Lighthouse (AI Game Master)

## 1. Who the Player Is
This game serves two audiences:
- **The Player**: Someone who enjoys story-driven puzzle adventures and wants to express intent in plain English (*"grab the brass lantern and head north"*, *"ask Bramwell what he's selling"*) without memorizing rigid 1980s verb-noun syntax, while still trusting that every puzzle is fair and solvable.
- **The Game Developer**: An engineer or reviewer who needs transparent observability into what the local 4B model parsed, which rules accepted or blocked each action, and how long each stage took.

## 2. What Makes the Game Fun and Fair
- **Natural input, deterministic physics**: Players can chain multi-step commands or phrase requests conversationally, while every rule in `RULES.md` (5-item inventory cap, locked doors, item conservation, `[0, 10]` health bounds, non-negative coins, fixed shopkeeper prices) is enforced strictly in Python code.
- **Truthful, atmospheric narration**: Because the narrator only runs *after* the rule engine and only receives validated outcomes, the story never claims a locked door opened or a discount was granted when the engine rejected it.
- **Clarification over guessing**: Ambiguous inputs (such as `"drop the lantern"` when carrying both `brass_lantern` and `copper_lantern`, or `"take it"` with no clear referent) pause and ask the player rather than mutating state on a guess.
- **Meaningful trade-offs**: Starting with 6 coins while needing both the `copper_key` (4 coins) and `prism_oil` (3 coins) encourages exploring the Tide Cellar or Keeper's Hall to sell spare goods to Bramwell, and the 5-item inventory limit creates natural routing decisions.

## 3. What Was Built
- **Data-driven World (`world.yaml`, `RULES.md`)**: *The Brassbell Lighthouse* on Tidecrest Isle—8 interconnected rooms, 12 unique items, 2 locked doors with permanent key unlocks, 1 cold-gust hazard room (`misty_gallery`), 1 jovial no-haggle shopkeeper (`bramwell`), and a clear beacon-lighting win condition.
- **Separated Engine Architecture (`app/`)**:
  - `world.py` & `engine.py`: Startup YAML loader with conservation checks, pure `RuleEngine`, and `check_invariants()` verification.
  - `parser.py` & `narrator.py`: Two-call OpenAI-compatible pipeline with `<think>` stripping, schema normalization, 1-shot repair retry, prompt-injection delimiters, and bounded prompt context (state summary + last 2 turns).
  - `storage.py`: SQLite persistence per `session_id` (survives restarts), named save/load slots, and JSONL turn logs.
  - `main.py`: FastAPI service matching the exact `/api/health`, `/api/new`, `/api/turn` contract plus UI session/save/load endpoints.
- **Accessible Web UI (`app/static/`)**: Two-column layout (plus toggleable developer debug panel), intro example chips, live thinking timer, distinct blocked-action and clarification cards, plain-language retry banner on 503 errors, and native `<dialog>` Save/Load modals.
- **Tests & Evals (`tests/`, `eval/`)**: 11 unit and API contract tests plus an automated eval harness covering 5 multi-turn sample sessions (~62 turns), the full winning walkthrough, and a 60-turn latency stability test.

## 4. What Was Cut and Why
- **Token-by-token streaming narration (FR-16)**: Cut in favor of a live elapsed-time thinking indicator so parser validation, engine execution, and truthful narration remain cleanly atomic and `/api/turn` stays pure JSON.
- **In-game `hint` command (FR-17)**: Cut to keep the action set strictly aligned with the 8 specified actions (`move`, `take`, `drop`, `use`, `talk`, `trade`, `look`, `inventory`).
- **Graphics, sound, and combat**: Excluded per non-goals so all effort went into rule soundness, error resilience, and developer observability.

## 5. What We Would Do Next
1. Benchmark and tune parser few-shot examples directly against a live `qwen3:4b` GPU instance to verify real-model action accuracy on subtle phrasings.
2. Add SSE streaming for the narrator step on a separate UI-only endpoint while preserving the exact JSON `/api/turn` contract.
3. Add headless Playwright browser tests covering keyboard-only navigation and Save/Load modal flows.

