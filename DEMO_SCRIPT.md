# 3-Minute Demo Video Script

Keep total runtime **3 minutes or less** and upload as an unlisted YouTube or Google Drive link accessible without signing in.

## 0:00 – 0:30 | Who the Game Is For & What You Built
- Introduce **The Brassbell Lighthouse**, an original 8-room text adventure built for story-first players who want natural language commands and developers who need strict rule safety.
- Highlight the core principle: the AI model proposes actions and narrates outcomes, while deterministic Python code (`RuleEngine`) owns every state change.

## 0:30 – 2:00 | Live Gameplay Walkthrough
Start the app (`make run` or `MOCK_LLM=1` / Ollama `qwen3:4b`) and open `http://localhost:8000`:
1. **Normal turn**: Click `"take the brass lantern"` (or type it) -> show inventory updating to `1 / 5`.
2. **Multi-action command**: Type `"go north and go east"` -> show `go north` succeeding to Windy Courtyard while `go east` is blocked by the locked oak door with an in-world `"Action blocked"` marker.
3. **Rejected action**: Try `"pick up the stone sundial"` -> show in-world rejection (`not_portable`), state unchanged.
4. **Shopkeeper**: Type `"go west"`, then `"talk to bramwell"`, then `"buy copper key"` -> show Bramwell's fixed-price stall, coin deduction (`6 -> 2`), and in-character dialogue.
5. **Debug panel**: Toggle **Debug panel** -> show raw model output, parsed actions, validation results (`valid`, `reason`), and per-stage timings (`parser_ms`, `engine_ms`, `narrator_ms`).

## 2:00 – 3:00 | Architecture, Evals & Next Step
- Show the architecture diagram from `README.md` (`Parser -> Schema Check -> RuleEngine -> SQLite -> Narrator`).
- Show `make test` passing and `eval_results.json` metrics (`action_accuracy`, `rule_violations: 0`, `walkthrough_won: true`, flat `early_avg` vs `late_avg` across 60 turns).
- State the one thing you'd add with another day (e.g., SSE token streaming for the narrator step and automated Playwright E2E UI tests).

