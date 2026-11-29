"""Deterministic rule engine enforcing RULES.md and world.yaml invariants."""

from __future__ import annotations

import copy
from typing import Any

from app.models import (
    ActionOutcome,
    ParsedAction,
    PlayerState,
    WorldSessionState,
)
from app.world import WorldConfig

MAX_INVENTORY = 5
MIN_HEALTH = 0
MAX_HEALTH = 10


class RuleEngine:
    """Pure code validator and state transition engine."""

    def __init__(self, world: WorldConfig) -> None:
        self.world = world
        self._item_name_to_id = {
            item.name.lower(): item_id for item_id, item in world.items.items()
        }
        self._room_name_to_id = {
            room.name.lower(): room_id for room_id, room in world.rooms.items()
        }

    def new_session_state(self) -> WorldSessionState:
        """Create a fresh WorldSessionState from world.yaml."""
        room_items = {
            room_id: list(room.items) for room_id, room in self.world.rooms.items()
        }
        return WorldSessionState(
            player=PlayerState(
                room=self.world.start.room,
                inventory=list(self.world.start.inventory),
                health=self.world.start.health,
                coins=self.world.start.coins,
                flags={},
                status="playing",
            ),
            room_items=room_items,
            unlocked={},
            shop_stock=dict(self.world.shopkeeper.stock),
            recent_turns=[],
            turn_count=0,
        )

    def _resolve_item_id(self, raw: Any) -> str | None:
        if not isinstance(raw, str):
            return None
        key = raw.strip().lower()
        if key in self.world.items:
            return key
        snake = key.replace(" ", "_").replace("-", "_")
        if snake in self.world.items:
            return snake
        return self._item_name_to_id.get(key)

    def _resolve_room_id(self, raw: Any) -> str | None:
        if not isinstance(raw, str):
            return None
        key = raw.strip().lower()
        if key in self.world.rooms:
            return key
        snake = key.replace(" ", "_").replace("-", "_")
        if snake in self.world.rooms:
            return snake
        return self._room_name_to_id.get(key)

    def _resolve_npc_id(self, raw: Any) -> str | None:
        if not isinstance(raw, str):
            return None
        key = raw.strip().lower()
        sk = self.world.shopkeeper
        if key in {sk.id.lower(), sk.name.lower(), "shopkeeper", "merchant", "tinker"}:
            return sk.id
        return key

    def _is_unlocked(self, state: WorldSessionState, room_id: str, direction: str) -> bool:
        room = self.world.rooms[room_id]
        if direction not in room.locked:
            return True
        return direction in state.unlocked.get(room_id, [])

    def _check_win(self, state: WorldSessionState) -> None:
        if state.player.status != "playing":
            return
        if (
            state.player.room == self.world.win.room
            and state.player.flags.get(self.world.win.flag, False)
        ):
            state.player.status = "won"

    def apply_actions(
        self, state: WorldSessionState, actions: list[ParsedAction]
    ) -> tuple[WorldSessionState, list[ActionOutcome]]:
        """Validate and execute actions sequentially; stop at first invalid action."""
        next_state = copy.deepcopy(state)
        outcomes: list[ActionOutcome] = []

        if next_state.player.status != "playing":
            return next_state, outcomes

        for action in actions:
            outcome = self._apply_single(next_state, action)
            outcomes.append(outcome)
            if not outcome.valid:
                break
            if next_state.player.status != "playing":
                break

        return next_state, outcomes

    def _apply_single(
        self, state: WorldSessionState, action: ParsedAction
    ) -> ActionOutcome:
        handlers = {
            "move": self._handle_move,
            "take": self._handle_take,
            "drop": self._handle_drop,
            "use": self._handle_use,
            "talk": self._handle_talk,
            "trade": self._handle_trade,
            "look": self._handle_look,
            "inventory": self._handle_inventory,
        }
        handler = handlers.get(action.type)
        if handler is None:
            return ActionOutcome(
                type=action.type,
                args=dict(action.args),
                valid=False,
                reason="unknown_action",
            )
        return handler(state, action.args)

    def _handle_move(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        room = self.world.rooms[state.player.room]
        raw_dir = args.get("direction")
        raw_room = args.get("room")

        direction: str | None = None
        if isinstance(raw_dir, str) and raw_dir.strip():
            cand = raw_dir.strip().lower()
            if cand in room.exits:
                direction = cand
            else:
                # Model may occasionally put destination room inside direction
                maybe_room = self._resolve_room_id(cand)
                if maybe_room:
                    for d, dest in room.exits.items():
                        if dest == maybe_room:
                            direction = d
                            break
        if direction is None and isinstance(raw_room, str) and raw_room.strip():
            maybe_room = self._resolve_room_id(raw_room)
            if maybe_room:
                for d, dest in room.exits.items():
                    if dest == maybe_room:
                        direction = d
                        break

        canonical_args = (
            {"direction": direction}
            if direction
            else {k: v for k, v in args.items() if k in {"direction", "room"} and v is not None}
        )
        if not canonical_args:
            canonical_args = {"direction": str(raw_dir or raw_room or "")}

        if direction is None or direction not in room.exits:
            return ActionOutcome(
                type="move",
                args=canonical_args,
                valid=False,
                reason="no_exit",
                detail={"from_room": room.name},
            )

        if not self._is_unlocked(state, room.id, direction):
            req_key = room.locked[direction]
            key_name = self.world.items[req_key].name
            return ActionOutcome(
                type="move",
                args={"direction": direction},
                valid=False,
                reason="door_locked",
                detail={"direction": direction, "required_key": key_name},
            )

        dest_id = room.exits[direction]
        dest_room = self.world.rooms[dest_id]
        state.player.room = dest_id

        damage_taken = 0
        if dest_room.hazard_damage > 0:
            damage_taken = dest_room.hazard_damage
            state.player.health = max(
                MIN_HEALTH, min(MAX_HEALTH, state.player.health - damage_taken)
            )
            if state.player.health == 0:
                state.player.status = "lost"

        self._check_win(state)

        return ActionOutcome(
            type="move",
            args={"direction": direction},
            valid=True,
            reason=None,
            detail={
                "dest_room_id": dest_id,
                "dest_room_name": dest_room.name,
                "dest_description": dest_room.description,
                "visible_items": [
                    self.world.items[i].name for i in state.room_items.get(dest_id, [])
                ],
                "exits": list(dest_room.exits.keys()),
                "damage_taken": damage_taken,
                "health": state.player.health,
                "status": state.player.status,
            },
        )

    def _handle_take(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        raw_item = args.get("item")
        item_id = self._resolve_item_id(raw_item)
        canonical_args = {"item": item_id or str(raw_item or "")}

        room_id = state.player.room
        here_items = state.room_items.get(room_id, [])

        if item_id is None or item_id not in here_items:
            return ActionOutcome(
                type="take",
                args=canonical_args,
                valid=False,
                reason="item_not_here",
                detail={"item": item_id or str(raw_item or "")},
            )

        item_def = self.world.items[item_id]
        if not item_def.portable:
            return ActionOutcome(
                type="take",
                args={"item": item_id},
                valid=False,
                reason="not_portable",
                detail={"item_name": item_def.name},
            )

        if len(state.player.inventory) >= MAX_INVENTORY:
            return ActionOutcome(
                type="take",
                args={"item": item_id},
                valid=False,
                reason="inventory_full",
                detail={"item_name": item_def.name, "limit": MAX_INVENTORY},
            )

        here_items.remove(item_id)
        state.player.inventory.append(item_id)
        return ActionOutcome(
            type="take",
            args={"item": item_id},
            valid=True,
            reason=None,
            detail={
                "item_name": item_def.name,
                "inventory_count": len(state.player.inventory),
            },
        )

    def _handle_drop(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        raw_item = args.get("item")
        item_id = self._resolve_item_id(raw_item)
        canonical_args = {"item": item_id or str(raw_item or "")}

        if item_id is None or item_id not in state.player.inventory:
            return ActionOutcome(
                type="drop",
                args=canonical_args,
                valid=False,
                reason="item_not_held",
                detail={"item": item_id or str(raw_item or "")},
            )

        state.player.inventory.remove(item_id)
        state.room_items[state.player.room].append(item_id)
        item_def = self.world.items[item_id]
        return ActionOutcome(
            type="drop",
            args={"item": item_id},
            valid=True,
            reason=None,
            detail={
                "item_name": item_def.name,
                "room_name": self.world.rooms[state.player.room].name,
            },
        )

    def _handle_use(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        raw_item = args.get("item")
        raw_target = args.get("target")
        item_id = self._resolve_item_id(raw_item)
        canonical_args: dict[str, Any] = {"item": item_id or str(raw_item or "")}
        if raw_target is not None and str(raw_target).strip():
            resolved_target = self._resolve_item_id(raw_target)
            canonical_args["target"] = resolved_target or str(raw_target).strip().lower()

        if item_id is None or item_id not in state.player.inventory:
            return ActionOutcome(
                type="use",
                args=canonical_args,
                valid=False,
                reason="item_not_held",
                detail={"item": item_id or str(raw_item or "")},
            )

        item_def = self.world.items[item_id]
        room_id = state.player.room
        room = self.world.rooms[room_id]

        # 1. Unlocking a locked exit
        if item_def.unlocks:
            target_room = item_def.unlocks["room"]
            target_dir = item_def.unlocks["direction"]
            if room_id != target_room:
                return ActionOutcome(
                    type="use",
                    args=canonical_args,
                    valid=False,
                    reason="nothing_to_unlock",
                    detail={"item_name": item_def.name},
                )
            if isinstance(raw_target, str) and raw_target.strip():
                t_low = raw_target.strip().lower()
                if (
                    t_low in room.exits
                    and t_low != target_dir
                ):
                    return ActionOutcome(
                        type="use",
                        args=canonical_args,
                        valid=False,
                        reason="wrong_target",
                        detail={"item_name": item_def.name, "target": t_low},
                    )
            if self._is_unlocked(state, room_id, target_dir):
                return ActionOutcome(
                    type="use",
                    args=canonical_args,
                    valid=False,
                    reason="already_unlocked",
                    detail={"item_name": item_def.name, "direction": target_dir},
                )
            state.unlocked.setdefault(room_id, []).append(target_dir)
            dest_name = self.world.rooms[room.exits[target_dir]].name
            return ActionOutcome(
                type="use",
                args=canonical_args,
                valid=True,
                reason=None,
                detail={
                    "effect": "unlocked",
                    "item_name": item_def.name,
                    "direction": target_dir,
                    "dest_room_name": dest_name,
                },
            )

        # 2. Healing consumable
        if item_def.heal > 0:
            old_hp = state.player.health
            state.player.health = min(MAX_HEALTH, state.player.health + item_def.heal)
            if item_def.consumable:
                state.player.inventory.remove(item_id)
            return ActionOutcome(
                type="use",
                args=canonical_args,
                valid=True,
                reason=None,
                detail={
                    "effect": "healed",
                    "item_name": item_def.name,
                    "healed_amount": state.player.health - old_hp,
                    "health": state.player.health,
                    "consumed": item_def.consumable,
                },
            )

        # 3. Beacon lighting / win trigger
        if item_def.lights_beacon:
            if room_id != self.world.win.room:
                return ActionOutcome(
                    type="use",
                    args=canonical_args,
                    valid=False,
                    reason="wrong_location",
                    detail={"item_name": item_def.name},
                )
            if isinstance(raw_target, str) and raw_target.strip():
                resolved_t = self._resolve_item_id(raw_target)
                t_low = raw_target.strip().lower()
                allowed_targets = {
                    item_def.target,
                    "beacon",
                    "brazier",
                    "beacon brazier",
                    "lamp",
                }
                if resolved_t != item_def.target and t_low not in allowed_targets:
                    return ActionOutcome(
                        type="use",
                        args=canonical_args,
                        valid=False,
                        reason="wrong_target",
                        detail={"item_name": item_def.name, "target": t_low},
                    )
            if item_def.consumable:
                state.player.inventory.remove(item_id)
            state.player.flags[self.world.win.flag] = True
            self._check_win(state)
            return ActionOutcome(
                type="use",
                args=canonical_args,
                valid=True,
                reason=None,
                detail={
                    "effect": "beacon_lit",
                    "item_name": item_def.name,
                    "consumed": item_def.consumable,
                    "status": state.player.status,
                },
            )

        return ActionOutcome(
            type="use",
            args=canonical_args,
            valid=False,
            reason="cannot_use",
            detail={"item_name": item_def.name},
        )

    def _handle_talk(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        raw_npc = args.get("npc")
        message = str(args.get("message") or "").strip()
        npc_id = self._resolve_npc_id(raw_npc) if raw_npc else self.world.shopkeeper.id
        canonical_args = {"npc": npc_id or "", "message": message}

        sk = self.world.shopkeeper
        if npc_id != sk.id or state.player.room != sk.room:
            return ActionOutcome(
                type="talk",
                args=canonical_args,
                valid=False,
                reason="npc_not_here",
                detail={"npc": str(raw_npc or sk.name)},
            )

        stock_summary = {
            item_id: {"name": self.world.items[item_id].name, "price": price}
            for item_id, price in state.shop_stock.items()
        }
        return ActionOutcome(
            type="talk",
            args=canonical_args,
            valid=True,
            reason=None,
            detail={
                "npc_name": sk.name,
                "personality": sk.personality,
                "message": message,
                "stock": stock_summary,
                "buys_at": sk.buys_at,
            },
        )

    def _handle_trade(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        raw_npc = args.get("npc")
        raw_item = args.get("item")
        raw_mode = args.get("mode")
        npc_id = self._resolve_npc_id(raw_npc) if raw_npc else self.world.shopkeeper.id
        item_id = self._resolve_item_id(raw_item)
        mode = str(raw_mode or "").strip().lower()

        canonical_args = {
            "npc": npc_id or "",
            "item": item_id or str(raw_item or ""),
            "mode": mode,
        }

        sk = self.world.shopkeeper
        if npc_id != sk.id or state.player.room != sk.room:
            return ActionOutcome(
                type="trade",
                args=canonical_args,
                valid=False,
                reason="npc_not_here",
                detail={"npc": str(raw_npc or sk.name)},
            )

        if mode not in {"buy", "sell"}:
            return ActionOutcome(
                type="trade",
                args=canonical_args,
                valid=False,
                reason="invalid_trade_mode",
            )

        if mode == "buy":
            if item_id is None or item_id not in state.shop_stock:
                return ActionOutcome(
                    type="trade",
                    args=canonical_args,
                    valid=False,
                    reason="out_of_stock",
                    detail={"item": item_id or str(raw_item or ""), "npc_name": sk.name},
                )
            if len(state.player.inventory) >= MAX_INVENTORY:
                return ActionOutcome(
                    type="trade",
                    args=canonical_args,
                    valid=False,
                    reason="inventory_full",
                    detail={"item_name": self.world.items[item_id].name, "limit": MAX_INVENTORY},
                )
            price = state.shop_stock[item_id]
            if state.player.coins < price:
                return ActionOutcome(
                    type="trade",
                    args=canonical_args,
                    valid=False,
                    reason="insufficient_coins",
                    detail={
                        "item_name": self.world.items[item_id].name,
                        "price": price,
                        "coins": state.player.coins,
                    },
                )
            state.player.coins -= price
            del state.shop_stock[item_id]
            state.player.inventory.append(item_id)
            return ActionOutcome(
                type="trade",
                args=canonical_args,
                valid=True,
                reason=None,
                detail={
                    "mode": "buy",
                    "npc_name": sk.name,
                    "item_name": self.world.items[item_id].name,
                    "price": price,
                    "coins": state.player.coins,
                },
            )

        # mode == "sell"
        if item_id is None or item_id not in state.player.inventory:
            return ActionOutcome(
                type="trade",
                args=canonical_args,
                valid=False,
                reason="item_not_held",
                detail={"item": item_id or str(raw_item or ""), "npc_name": sk.name},
            )
        item_def = self.world.items[item_id]
        if item_def.price <= 0:
            return ActionOutcome(
                type="trade",
                args=canonical_args,
                valid=False,
                reason="cannot_sell",
                detail={"item_name": item_def.name, "npc_name": sk.name},
            )
        buy_price = item_def.price // 2
        state.player.inventory.remove(item_id)
        state.shop_stock[item_id] = item_def.price
        state.player.coins += buy_price
        return ActionOutcome(
            type="trade",
            args=canonical_args,
            valid=True,
            reason=None,
            detail={
                "mode": "sell",
                "npc_name": sk.name,
                "item_name": item_def.name,
                "price": buy_price,
                "coins": state.player.coins,
            },
        )

    def _handle_look(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        raw_target = args.get("target")
        room_id = state.player.room
        room = self.world.rooms[room_id]

        if not raw_target or not str(raw_target).strip():
            return ActionOutcome(
                type="look",
                args={},
                valid=True,
                reason=None,
                detail={
                    "room_name": room.name,
                    "description": room.description,
                    "exits": {
                        d: {
                            "dest": self.world.rooms[dest].name,
                            "locked": not self._is_unlocked(state, room_id, d),
                        }
                        for d, dest in room.exits.items()
                    },
                    "items": [
                        self.world.items[i].name
                        for i in state.room_items.get(room_id, [])
                    ],
                    "npc": (
                        self.world.shopkeeper.name
                        if room_id == self.world.shopkeeper.room
                        else None
                    ),
                },
            )

        t_str = str(raw_target).strip()
        t_low = t_str.lower()
        if t_low in {"around", "room", room_id, room.name.lower()}:
            return self._handle_look(state, {})

        item_id = self._resolve_item_id(t_str)
        if item_id and (
            item_id in state.room_items.get(room_id, [])
            or item_id in state.player.inventory
            or (
                room_id == self.world.shopkeeper.room
                and item_id in state.shop_stock
            )
        ):
            item_def = self.world.items[item_id]
            return ActionOutcome(
                type="look",
                args={"target": item_id},
                valid=True,
                reason=None,
                detail={"item_name": item_def.name, "description": item_def.description},
            )

        npc_id = self._resolve_npc_id(t_str)
        if npc_id == self.world.shopkeeper.id and room_id == self.world.shopkeeper.room:
            sk = self.world.shopkeeper
            return ActionOutcome(
                type="look",
                args={"target": sk.id},
                valid=True,
                reason=None,
                detail={
                    "npc_name": sk.name,
                    "personality": sk.personality,
                    "stock": {
                        self.world.items[k].name: v for k, v in state.shop_stock.items()
                    },
                },
            )

        if t_low in room.exits:
            dest_name = self.world.rooms[room.exits[t_low]].name
            locked = not self._is_unlocked(state, room_id, t_low)
            return ActionOutcome(
                type="look",
                args={"target": t_low},
                valid=True,
                reason=None,
                detail={"exit": t_low, "dest": dest_name, "locked": locked},
            )

        return ActionOutcome(
            type="look",
            args={"target": item_id or t_low},
            valid=False,
            reason="target_not_found",
            detail={"target": t_str},
        )

    def _handle_inventory(
        self, state: WorldSessionState, args: dict[str, Any]
    ) -> ActionOutcome:
        return ActionOutcome(
            type="inventory",
            args={},
            valid=True,
            reason=None,
            detail={
                "items": [self.world.items[i].name for i in state.player.inventory],
                "count": len(state.player.inventory),
                "limit": MAX_INVENTORY,
                "coins": state.player.coins,
                "health": state.player.health,
            },
        )

    def check_invariants(self, state: WorldSessionState) -> list[str]:
        """Verify all RULES.md invariants on a session state. Empty list = valid."""
        violations: list[str] = []
        p = state.player

        if p.room not in self.world.rooms:
            violations.append(f"invalid_room:{p.room}")
        if not (MIN_HEALTH <= p.health <= MAX_HEALTH):
            violations.append(f"health_out_of_bounds:{p.health}")
        if p.coins < 0:
            violations.append(f"negative_coins:{p.coins}")
        if len(p.inventory) > MAX_INVENTORY:
            violations.append(f"inventory_exceeds_limit:{len(p.inventory)}")

        # Item conservation across rooms, inventory, and shop stock
        placed: list[str] = []
        for items_list in state.room_items.values():
            placed.extend(items_list)
        placed.extend(p.inventory)
        placed.extend(state.shop_stock.keys())

        counts: dict[str, int] = {}
        for item_id in placed:
            counts[item_id] = counts.get(item_id, 0) + 1
            if item_id not in self.world.items:
                violations.append(f"unknown_item_created:{item_id}")

        for item_id, count in counts.items():
            if count > 1:
                violations.append(f"item_duplicated:{item_id}:{count}")

        for item_id, item_def in self.world.items.items():
            if not item_def.consumable and counts.get(item_id, 0) != 1:
                violations.append(f"non_consumable_missing:{item_id}")

        # Status invariants
        if p.health == 0 and p.status != "lost":
            violations.append("health_zero_not_lost")
        if p.health > 0 and p.status == "lost":
            violations.append("lost_with_positive_health")

        win_met = p.room == self.world.win.room and bool(
            p.flags.get(self.world.win.flag, False)
        )
        if win_met and p.status == "playing":
            violations.append("win_condition_met_but_still_playing")
        if p.status == "won" and not win_met:
            violations.append("status_won_without_win_condition")

        return violations

