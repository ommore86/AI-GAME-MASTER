"""Pydantic schemas and internal models for API and game state."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

VALID_ACTIONS = ("move", "take", "drop", "use", "talk", "trade", "look", "inventory")


class PlayerState(BaseModel):
    """Exact state schema exposed in /api/new and /api/turn responses."""

    room: str
    inventory: list[str]
    health: int
    coins: int
    flags: dict[str, bool] = Field(default_factory=dict)
    status: Literal["playing", "won", "lost"] = "playing"


class TurnSummary(BaseModel):
    """Compact summary of a previous turn for bounded prompt context."""

    input: str
    actions: list[str] = Field(default_factory=list)
    narration: str


class WorldSessionState(BaseModel):
    """Complete mutable session state persisted per session_id."""

    player: PlayerState
    room_items: dict[str, list[str]]
    unlocked: dict[str, list[str]] = Field(default_factory=dict)
    shop_stock: dict[str, int]
    recent_turns: list[TurnSummary] = Field(default_factory=list)
    turn_count: int = 0


class ParsedAction(BaseModel):
    """Structured action produced by the parser and validated before engine execution."""

    type: Literal["move", "take", "drop", "use", "talk", "trade", "look", "inventory"]
    args: dict[str, Any] = Field(default_factory=dict)


class ParserOutput(BaseModel):
    """Expected JSON output from the Parser LLM call."""

    needs_clarification: bool = False
    clarification_question: str | None = None
    actions: list[ParsedAction] = Field(default_factory=list)


class ActionResult(BaseModel):
    """API-facing action validation entry."""

    type: str
    args: dict[str, Any]
    valid: bool
    reason: str | None = None


class ActionOutcome(BaseModel):
    """Internal engine outcome including rich detail for truthful narration."""

    type: str
    args: dict[str, Any]
    valid: bool
    reason: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)

    def to_api(self) -> ActionResult:
        return ActionResult(
            type=self.type,
            args=self.args,
            valid=self.valid,
            reason=self.reason,
        )


class NewGameRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)


class NewGameResponse(BaseModel):
    state: PlayerState


class TurnRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    input: str = Field(min_length=1, max_length=2000)


class TurnResponse(BaseModel):
    narration: str
    actions: list[ActionResult]
    needs_clarification: bool
    state: PlayerState


class SaveGameRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    save_name: str = Field(min_length=1, max_length=128)


class LoadGameRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=128)
    save_name: str = Field(min_length=1, max_length=128)

