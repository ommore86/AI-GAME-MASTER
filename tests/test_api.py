"""API contract, persistence, error-handling, and LLM parser-resilience tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from app.config import Settings
from app.llm import LLMUnavailableError, strip_thinking
from app.main import create_app


def _make_settings(tmp_path: Path, mock_llm: bool = True) -> Settings:
    return Settings(
        llm_base_url="http://localhost:11434/v1",
        llm_model="qwen3:4b",
        llm_api_key="none",
        llm_timeout_seconds=5.0,
        mock_llm=mock_llm,
        world_path=Path("world.yaml"),
        rules_path=Path("RULES.md"),
        db_path=tmp_path / "test_game.db",
        turn_log_path=tmp_path / "turns.jsonl",
        port=8000,
    )


def test_health_new_turn_and_persistence_across_restart(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path, mock_llm=True)
    app1 = create_app(cfg)
    client1 = TestClient(app1)

    r_health = client1.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json() == {"ok": True}

    r_new = client1.post("/api/new", json={"session_id": "g1"})
    assert r_new.status_code == 200
    assert r_new.json() == {
        "state": {
            "room": "boathouse",
            "inventory": [],
            "health": 10,
            "coins": 6,
            "flags": {},
            "status": "playing",
        }
    }

    r_turn = client1.post(
        "/api/turn",
        json={"session_id": "g1", "input": "take the brass lantern and go north"},
    )
    assert r_turn.status_code == 200
    body = r_turn.json()
    assert set(body.keys()) == {"narration", "actions", "needs_clarification", "state"}
    assert body["needs_clarification"] is False
    assert body["actions"] == [
        {"type": "take", "args": {"item": "brass_lantern"}, "valid": True, "reason": None},
        {"type": "move", "args": {"direction": "north"}, "valid": True, "reason": None},
    ]
    assert body["state"]["room"] == "courtyard"
    assert body["state"]["inventory"] == ["brass_lantern"]

    # Simulate app restart with fresh app instance sharing same SQLite DB
    app2 = create_app(cfg)
    client2 = TestClient(app2)
    r_turn2 = client2.post(
        "/api/turn", json={"session_id": "g1", "input": "go west"}
    )
    assert r_turn2.status_code == 200
    assert r_turn2.json()["state"]["room"] == "market_stall"
    assert r_turn2.json()["state"]["inventory"] == ["brass_lantern"]


def test_api_error_shapes_400_404_and_503_no_state_change(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path, mock_llm=False)
    app = create_app(cfg)
    client = TestClient(app)

    # Malformed JSON -> 400
    r_bad_json = client.post(
        "/api/new",
        content="{not valid json",
        headers={"Content-Type": "application/json"},
    )
    assert r_bad_json.status_code == 400
    assert "error" in r_bad_json.json()

    # Missing required field -> 400
    r_missing = client.post("/api/turn", json={"session_id": "g1"})
    assert r_missing.status_code == 400
    assert "error" in r_missing.json()

    # Unknown session_id -> 404
    r_unknown = client.post("/api/turn", json={"session_id": "missing", "input": "look"})
    assert r_unknown.status_code == 404
    assert "error" in r_unknown.json()

    # Valid new game, then LLM unavailable -> 503 and state must not change
    client.post("/api/new", json={"session_id": "g1"})
    app.state.parser.llm.chat_completion = AsyncMock(
        side_effect=LLMUnavailableError("timeout")
    )
    r_503 = client.post("/api/turn", json={"session_id": "g1", "input": "take brass lantern"})
    assert r_503.status_code == 503
    assert "error" in r_503.json()

    saved_state = app.state.store.load_session("g1")
    assert saved_state is not None
    assert saved_state.player.room == "boathouse"
    assert saved_state.player.inventory == []


def test_qwen_thinking_strip_and_broken_json_retry(tmp_path: Path) -> None:
    assert strip_thinking("<think>long chain of thought</think>\n{\"actions\": []}") == '{"actions": []}'

    cfg = _make_settings(tmp_path, mock_llm=False)
    app = create_app(cfg)
    client = TestClient(app)
    client.post("/api/new", json={"session_id": "g1"})

    # First parser call returns broken JSON with <think> tags, second call repairs it, third call narrates
    app.state.parser.llm.chat_completion = AsyncMock(
        side_effect=[
            "<think>hmm</think> {broken json",
            '<think>fixed</think> {"needs_clarification": false, "clarification_question": null, "actions": [{"type": "take", "args": {"item": "brass_lantern"}}]}',
            "<think>narrating</think> You lift the sturdy brass lantern.",
        ]
    )
    r = client.post("/api/turn", json={"session_id": "g1", "input": "grab the brass lantern"})
    assert r.status_code == 200
    body = r.json()
    assert body["actions"] == [
        {"type": "take", "args": {"item": "brass_lantern"}, "valid": True, "reason": None}
    ]
    assert body["state"]["inventory"] == ["brass_lantern"]
    assert "<think>" not in body["narration"]


def test_save_and_load_slots_and_walkthrough_in_mock_mode(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path, mock_llm=True)
    app = create_app(cfg)
    client = TestClient(app)

    client.post("/api/new", json={"session_id": "ui1"})
    client.post("/api/turn", json={"session_id": "ui1", "input": "take brass lantern"})
    r_save = client.post("/api/save", json={"session_id": "ui1", "save_name": "checkpoint1"})
    assert r_save.status_code == 200

    # Reset game, then load checkpoint1
    client.post("/api/new", json={"session_id": "ui1"})
    r_load = client.post("/api/load", json={"session_id": "ui1", "save_name": "checkpoint1"})
    assert r_load.status_code == 200
    assert r_load.json()["state"]["inventory"] == ["brass_lantern"]

    # Run full walkthrough through /api/turn
    client.post("/api/new", json={"session_id": "walk1"})
    cmds = [
        line.strip()
        for line in Path("eval/walkthrough.txt").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    last_body = None
    for cmd in cmds:
        resp = client.post("/api/turn", json={"session_id": "walk1", "input": cmd})
        assert resp.status_code == 200
        last_body = resp.json()
    assert last_body is not None
    assert last_body["state"]["status"] == "won"
    assert last_body["state"]["room"] == "beacon_tower"

    # Turn after win returns 200 with no actions and unchanged state
    post_win = client.post("/api/turn", json={"session_id": "walk1", "input": "go down"})
    assert post_win.status_code == 200
    assert post_win.json()["actions"] == []
    assert post_win.json()["state"] == last_body["state"]


def test_ui_assets_and_session_detail_endpoint(tmp_path: Path) -> None:
    cfg = _make_settings(tmp_path, mock_llm=True)
    app = create_app(cfg)
    client = TestClient(app)

    r_index = client.get("/")
    assert r_index.status_code == 200
    assert "The Brassbell Lighthouse" in r_index.text

    r_css = client.get("/static/styles.css")
    assert r_css.status_code == 200

    r_js = client.get("/static/app.js")
    assert r_js.status_code == 200

    client.post("/api/new", json={"session_id": "ui_detail"})
    client.post("/api/turn", json={"session_id": "ui_detail", "input": "take brass lantern"})
    r_detail = client.get("/api/session/ui_detail")
    assert r_detail.status_code == 200
    detail = r_detail.json()
    assert detail["room"]["id"] == "boathouse"
    assert len(detail["debug_logs"]) == 1
    assert detail["debug_logs"][0]["actions"][0]["valid"] is True

