"""Unit tests for the deterministic rule engine (no LLM required)."""

from __future__ import annotations

from pathlib import Path

from app.engine import MAX_INVENTORY, RuleEngine
from app.models import ParsedAction
from app.world import load_world

WORLD_PATH = Path("world.yaml")


def make_engine() -> RuleEngine:
    return RuleEngine(load_world(WORLD_PATH))


def test_movement_valid_and_invalid_exits() -> None:
    engine = make_engine()
    state = engine.new_session_state()

    # Valid exit: boathouse -> north -> courtyard
    state, outcomes = engine.apply_actions(
        state, [ParsedAction(type="move", args={"direction": "north"})]
    )
    assert outcomes[0].valid is True
    assert state.player.room == "courtyard"
    assert engine.check_invariants(state) == []

    # Invalid exit: courtyard has no 'north'
    state, outcomes = engine.apply_actions(
        state, [ParsedAction(type="move", args={"direction": "north"})]
    )
    assert outcomes[0].valid is False
    assert outcomes[0].reason == "no_exit"
    assert state.player.room == "courtyard"
    assert engine.check_invariants(state) == []


def test_locked_door_with_and_without_key_permanent_unlock() -> None:
    engine = make_engine()
    state = engine.new_session_state()

    # Go to courtyard
    state, _ = engine.apply_actions(
        state, [ParsedAction(type="move", args={"direction": "north"})]
    )
    # Try locked east door without key
    state, outcomes = engine.apply_actions(
        state, [ParsedAction(type="move", args={"direction": "east"})]
    )
    assert outcomes[0].valid is False
    assert outcomes[0].reason == "door_locked"
    assert state.player.room == "courtyard"

    # Buy copper_key at market_stall
    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(type="move", args={"direction": "west"}),
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "copper_key", "mode": "buy"},
            ),
            ParsedAction(type="move", args={"direction": "east"}),
            ParsedAction(type="use", args={"item": "copper_key", "target": "east"}),
            ParsedAction(type="move", args={"direction": "east"}),
        ],
    )
    assert all(o.valid for o in outcomes)
    assert state.player.room == "keepers_hall"
    assert "copper_key" in state.player.inventory  # Key not consumed

    # Return west and re-enter east without using key again (permanently unlocked)
    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(type="move", args={"direction": "west"}),
            ParsedAction(type="move", args={"direction": "east"}),
        ],
    )
    assert all(o.valid for o in outcomes)
    assert state.player.room == "keepers_hall"
    assert engine.check_invariants(state) == []


def test_inventory_limit_and_non_portable_items() -> None:
    engine = make_engine()
    state = engine.new_session_state()

    # Non-portable item in courtyard
    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(type="move", args={"direction": "north"}),
            ParsedAction(type="take", args={"item": "stone_sundial"}),
        ],
    )
    assert outcomes[0].valid is True
    assert outcomes[1].valid is False
    assert outcomes[1].reason == "not_portable"

    # Fill inventory to 5 items
    state = engine.new_session_state()
    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(type="take", args={"item": "brass_lantern"}),
            ParsedAction(type="take", args={"item": "coiled_rope"}),
            ParsedAction(type="move", args={"direction": "east"}),
            ParsedAction(type="take", args={"item": "copper_lantern"}),
            ParsedAction(type="take", args={"item": "sea_biscuit"}),
            ParsedAction(type="move", args={"direction": "west"}),
            ParsedAction(type="move", args={"direction": "north"}),
            ParsedAction(type="move", args={"direction": "west"}),
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "copper_key", "mode": "buy"},
            ),
        ],
    )
    assert all(o.valid for o in outcomes)
    assert len(state.player.inventory) == MAX_INVENTORY

    # Buying 6th item fails with inventory_full and does not deduct coins
    coins_before = state.player.coins
    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "herbal_tonic", "mode": "buy"},
            )
        ],
    )
    assert outcomes[0].valid is False
    assert outcomes[0].reason == "inventory_full"
    assert state.player.coins == coins_before
    assert engine.check_invariants(state) == []


def test_trading_buy_sell_bounds_and_conservation() -> None:
    engine = make_engine()
    state = engine.new_session_state()

    # Cannot trade outside shop
    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "copper_key", "mode": "buy"},
            )
        ],
    )
    assert outcomes[0].valid is False
    assert outcomes[0].reason == "npc_not_here"

    # Go to shop, buy copper_key (4 coins -> 2 left), fail prism_oil (3 coins), sell brass_lantern (+2 -> 4 coins)
    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(type="take", args={"item": "brass_lantern"}),
            ParsedAction(type="move", args={"direction": "north"}),
            ParsedAction(type="move", args={"direction": "west"}),
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "copper_key", "mode": "buy"},
            ),
        ],
    )
    assert state.player.coins == 2
    assert "copper_key" not in state.shop_stock

    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "prism_oil", "mode": "buy"},
            )
        ],
    )
    assert outcomes[0].valid is False
    assert outcomes[0].reason == "insufficient_coins"
    assert state.player.coins == 2

    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "brass_lantern", "mode": "sell"},
            ),
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "prism_oil", "mode": "buy"},
            ),
        ],
    )
    assert all(o.valid for o in outcomes)
    assert state.player.coins == 1  # 2 + floor(4/2) - 3 = 1
    assert "brass_lantern" in state.shop_stock
    assert engine.check_invariants(state) == []


def test_multi_action_stops_at_first_failure() -> None:
    engine = make_engine()
    state = engine.new_session_state()

    state, outcomes = engine.apply_actions(
        state,
        [
            ParsedAction(type="take", args={"item": "brass_lantern"}),
            ParsedAction(type="move", args={"direction": "south"}),  # invalid
            ParsedAction(type="move", args={"direction": "north"}),  # must NOT run
        ],
    )
    assert len(outcomes) == 2
    assert outcomes[0].valid is True
    assert outcomes[1].valid is False
    assert outcomes[1].reason == "no_exit"
    assert state.player.room == "boathouse"
    assert state.player.inventory == ["brass_lantern"]
    assert engine.check_invariants(state) == []


def test_health_hazard_healing_win_and_loss() -> None:
    engine = make_engine()
    state = engine.new_session_state()

    # Reach misty_gallery and take 2 hazard damage
    state, _ = engine.apply_actions(
        state,
        [
            ParsedAction(type="move", args={"direction": "east"}),
            ParsedAction(type="take", args={"item": "sea_biscuit"}),
            ParsedAction(type="move", args={"direction": "west"}),
            ParsedAction(type="move", args={"direction": "north"}),
            ParsedAction(type="move", args={"direction": "west"}),
            ParsedAction(
                type="trade",
                args={"npc": "bramwell", "item": "copper_key", "mode": "buy"},
            ),
            ParsedAction(type="move", args={"direction": "east"}),
            ParsedAction(type="use", args={"item": "copper_key"}),
            ParsedAction(type="move", args={"direction": "east"}),
            ParsedAction(type="move", args={"direction": "north"}),
            ParsedAction(type="take", args={"item": "star_key"}),
            ParsedAction(type="move", args={"direction": "south"}),
            ParsedAction(type="use", args={"item": "star_key"}),
            ParsedAction(type="move", args={"direction": "up"}),
        ],
    )
    assert state.player.room == "misty_gallery"
    assert state.player.health == 8

    # Heal back to 10 with sea_biscuit (consumed)
    state, outcomes = engine.apply_actions(
        state, [ParsedAction(type="use", args={"item": "sea_biscuit"})]
    )
    assert outcomes[0].valid is True
    assert state.player.health == 10
    assert "sea_biscuit" not in state.player.inventory
    assert engine.check_invariants(state) == []

    # Repeatedly enter misty_gallery until health == 0 -> status == "lost"
    for _ in range(5):
        state, _ = engine.apply_actions(
            state,
            [
                ParsedAction(type="move", args={"direction": "down"}),
                ParsedAction(type="move", args={"direction": "up"}),
            ],
        )
    assert state.player.health == 0
    assert state.player.status == "lost"
    assert engine.check_invariants(state) == []

    # Further actions do nothing after loss
    state_after, outcomes_after = engine.apply_actions(
        state, [ParsedAction(type="move", args={"direction": "down"})]
    )
    assert outcomes_after == []
    assert state_after.player == state.player


def test_win_condition_full_walkthrough() -> None:
    engine = make_engine()
    state = engine.new_session_state()

    script = [
        ParsedAction(type="take", args={"item": "brass_lantern"}),
        ParsedAction(type="move", args={"direction": "east"}),
        ParsedAction(type="take", args={"item": "copper_lantern"}),
        ParsedAction(type="take", args={"item": "sea_biscuit"}),
        ParsedAction(type="move", args={"direction": "west"}),
        ParsedAction(type="move", args={"direction": "north"}),
        ParsedAction(type="move", args={"direction": "west"}),
        ParsedAction(type="trade", args={"npc": "bramwell", "item": "copper_key", "mode": "buy"}),
        ParsedAction(type="trade", args={"npc": "bramwell", "item": "copper_lantern", "mode": "sell"}),
        ParsedAction(type="trade", args={"npc": "bramwell", "item": "prism_oil", "mode": "buy"}),
        ParsedAction(type="move", args={"direction": "east"}),
        ParsedAction(type="use", args={"item": "copper_key", "target": "east"}),
        ParsedAction(type="move", args={"direction": "east"}),
        ParsedAction(type="take", args={"item": "silver_compass"}),
        ParsedAction(type="move", args={"direction": "north"}),
        ParsedAction(type="drop", args={"item": "copper_key"}),
        ParsedAction(type="take", args={"item": "star_key"}),
        ParsedAction(type="move", args={"direction": "south"}),
        ParsedAction(type="use", args={"item": "star_key", "target": "up"}),
        ParsedAction(type="move", args={"direction": "up"}),
        ParsedAction(type="use", args={"item": "sea_biscuit"}),
        ParsedAction(type="move", args={"direction": "up"}),
        ParsedAction(type="use", args={"item": "prism_oil", "target": "beacon_brazier"}),
    ]
    state, outcomes = engine.apply_actions(state, script)
    assert all(o.valid for o in outcomes)
    assert state.player.room == "beacon_tower"
    assert state.player.flags.get("beacon_lit") is True
    assert state.player.status == "won"
    assert engine.check_invariants(state) == []

