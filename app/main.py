"""FastAPI application exposing the graded API contract and UI endpoints."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.engine import RuleEngine
from app.llm import LLMUnavailableError, OpenAICompatClient
from app.mock_llm import MockLLM
from app.models import (
    LoadGameRequest,
    NewGameRequest,
    NewGameResponse,
    SaveGameRequest,
    TurnRequest,
    TurnResponse,
    TurnSummary,
)
from app.narrator import GameNarrator
from app.parser import CommandParser
from app.storage import GameStore
from app.world import load_world

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and wire the FastAPI application from Settings."""
    cfg = settings or get_settings()
    world = load_world(cfg.world_path)
    engine = RuleEngine(world)
    store = GameStore(cfg.db_path, cfg.turn_log_path)
    llm_client = OpenAICompatClient(cfg)
    mock_llm = MockLLM(world)
    parser = CommandParser(world, llm_client, mock_llm, use_mock=cfg.mock_llm)
    narrator = GameNarrator(world, llm_client, mock_llm, use_mock=cfg.mock_llm)

    app = FastAPI(title="AI Game Master — Brassbell Lighthouse")
    app.state.settings = cfg
    app.state.world = world
    app.state.engine = engine
    app.state.store = store
    app.state.parser = parser
    app.state.narrator = narrator

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={"error": f"Malformed JSON or missing fields: {exc.errors()}"},
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(
        request: Request, exc: HTTPException
    ) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": str(exc.detail)},
        )

    @app.get("/api/health")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/api/new", response_model=NewGameResponse)
    async def new_game(req: NewGameRequest) -> NewGameResponse:
        state = engine.new_session_state()
        store.clear_turn_logs(req.session_id)
        store.save_session(req.session_id, state)
        return NewGameResponse(state=state.player)

    @app.post("/api/turn", response_model=TurnResponse)
    async def play_turn(req: TurnRequest) -> TurnResponse:
        t0 = time.perf_counter()
        state = store.load_session(req.session_id)
        if state is None:
            raise HTTPException(
                status_code=404, detail=f"Unknown session_id: {req.session_id}"
            )

        # Turn sent after the game ended: 200, no actions, state unchanged
        if state.player.status != "playing":
            closing = (
                "The beacon already burns bright across Tidecrest Isle—the game is won. Start a new game to play again."
                if state.player.status == "won"
                else "The storm has claimed your strength—the game is over. Start a new game to try again."
            )
            return TurnResponse(
                narration=closing,
                actions=[],
                needs_clarification=False,
                state=state.player,
            )

        # Hint shortcut (FR-17, optional convenience) or standard model turn
        try:
            t_parse_start = time.perf_counter()
            parsed, raw_parser, parser_prompt = await parser.parse(req.input, state)
            t_parse_ms = round((time.perf_counter() - t_parse_start) * 1000, 1)
        except LLMUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        if parsed.needs_clarification:
            question = (
                parsed.clarification_question
                or "Could you clarify what you want to do?"
            )
            total_ms = round((time.perf_counter() - t0) * 1000, 1)
            store.log_turn(
                req.session_id,
                state.turn_count + 1,
                req.input,
                {
                    "parser_prompt_chars": len(parser_prompt),
                    "raw_parser": raw_parser,
                    "raw_narrator": None,
                    "actions": [],
                    "needs_clarification": True,
                    "timings_ms": {
                        "parser_ms": t_parse_ms,
                        "engine_ms": 0.0,
                        "narrator_ms": 0.0,
                        "total_ms": total_ms,
                    },
                },
            )
            return TurnResponse(
                narration=question,
                actions=[],
                needs_clarification=True,
                state=state.player,
            )

        t_eng_start = time.perf_counter()
        next_state, outcomes = engine.apply_actions(state, parsed.actions)
        t_eng_ms = round((time.perf_counter() - t_eng_start) * 1000, 2)

        try:
            t_narr_start = time.perf_counter()
            narration, raw_narrator = await narrator.narrate(
                req.input, outcomes, next_state
            )
            t_narr_ms = round((time.perf_counter() - t_narr_start) * 1000, 1)
        except LLMUnavailableError as exc:
            # State is NOT saved if narrator fails/times out (NFR-4)
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        next_state.turn_count += 1
        next_state.recent_turns = (
            next_state.recent_turns
            + [
                TurnSummary(
                    input=req.input,
                    actions=[
                        f"{o.type}({o.args})->{'ok' if o.valid else o.reason}"
                        for o in outcomes
                    ],
                    narration=narration,
                )
            ]
        )[-2:]

        store.save_session(req.session_id, next_state)

        api_actions = [o.to_api() for o in outcomes]
        total_ms = round((time.perf_counter() - t0) * 1000, 1)
        store.log_turn(
            req.session_id,
            next_state.turn_count,
            req.input,
            {
                "parser_prompt_chars": len(parser_prompt),
                "raw_parser": raw_parser,
                "raw_narrator": raw_narrator,
                "actions": [a.model_dump() for a in api_actions],
                "needs_clarification": False,
                "timings_ms": {
                    "parser_ms": t_parse_ms,
                    "engine_ms": t_eng_ms,
                    "narrator_ms": t_narr_ms,
                    "total_ms": total_ms,
                },
            },
        )

        return TurnResponse(
            narration=narration,
            actions=api_actions,
            needs_clarification=False,
            state=next_state.player,
        )

    @app.get("/api/session/{session_id}")
    async def get_session_detail(session_id: str) -> dict[str, Any]:
        """Rich UI state endpoint (room details, exits, items, shop, debug logs)."""
        state = store.load_session(session_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Unknown session_id: {session_id}")

        room_id = state.player.room
        room = world.rooms[room_id]
        exits = [
            {
                "direction": d,
                "room_id": dest,
                "room_name": world.rooms[dest].name,
                "locked": d in room.locked and d not in state.unlocked.get(room_id, []),
            }
            for d, dest in room.exits.items()
        ]
        room_items = [
            {
                "id": iid,
                "name": world.items[iid].name,
                "portable": world.items[iid].portable,
            }
            for iid in state.room_items.get(room_id, [])
        ]
        inventory_items = [
            {
                "id": iid,
                "name": world.items[iid].name,
                "description": world.items[iid].description,
            }
            for iid in state.player.inventory
        ]
        shop = None
        if room_id == world.shopkeeper.room:
            shop = {
                "id": world.shopkeeper.id,
                "name": world.shopkeeper.name,
                "personality": world.shopkeeper.personality,
                "stock": [
                    {
                        "id": iid,
                        "name": world.items[iid].name,
                        "price": price,
                    }
                    for iid, price in state.shop_stock.items()
                ],
                "buys_at": world.shopkeeper.buys_at,
            }

        return {
            "session_id": session_id,
            "state": state.player.model_dump(),
            "room": {
                "id": room.id,
                "name": room.name,
                "description": room.description,
                "exits": exits,
                "items": room_items,
            },
            "inventory_details": inventory_items,
            "shop": shop,
            "turn_count": state.turn_count,
            "debug_logs": store.get_turn_logs(session_id, limit=50),
        }

    @app.get("/api/saves")
    async def list_saves() -> dict[str, Any]:
        return {"saves": store.list_saves()}

    @app.post("/api/save")
    async def save_game(req: SaveGameRequest) -> dict[str, Any]:
        state = store.load_session(req.session_id)
        if state is None:
            raise HTTPException(status_code=404, detail=f"Unknown session_id: {req.session_id}")
        store.save_slot(req.save_name, req.session_id, state)
        return {"ok": True, "save_name": req.save_name}

    @app.post("/api/load")
    async def load_game(req: LoadGameRequest) -> dict[str, Any]:
        loaded = store.load_slot(req.save_name)
        if loaded is None:
            raise HTTPException(status_code=404, detail=f"Save not found: {req.save_name}")
        store.save_session(req.session_id, loaded)
        return {"ok": True, "state": loaded.player.model_dump()}

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app


app = create_app()

