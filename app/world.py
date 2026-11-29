"""World loader and schema validation for world.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class RoomDef:
    id: str
    name: str
    description: str
    exits: dict[str, str]
    locked: dict[str, str] = field(default_factory=dict)
    items: list[str] = field(default_factory=list)
    hazard_damage: int = 0


@dataclass(frozen=True)
class ItemDef:
    id: str
    name: str
    portable: bool
    price: int = 0
    consumable: bool = False
    heal: int = 0
    lights_beacon: bool = False
    target: str | None = None
    unlocks: dict[str, str] | None = None
    description: str = ""


@dataclass(frozen=True)
class ShopkeeperDef:
    id: str
    name: str
    room: str
    personality: str
    stock: dict[str, int]
    buys_at: str = "half price, rounded down"


@dataclass(frozen=True)
class WinDef:
    room: str
    flag: str


@dataclass(frozen=True)
class StartDef:
    room: str
    health: int
    coins: int
    inventory: list[str]


@dataclass(frozen=True)
class WorldConfig:
    start: StartDef
    rooms: dict[str, RoomDef]
    items: dict[str, ItemDef]
    shopkeeper: ShopkeeperDef
    win: WinDef


def load_world(path: Path) -> WorldConfig:
    """Load and validate world.yaml from disk."""
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))

    start_raw = raw["start"]
    start = StartDef(
        room=str(start_raw["room"]),
        health=int(start_raw["health"]),
        coins=int(start_raw["coins"]),
        inventory=[str(i) for i in start_raw.get("inventory", [])],
    )

    rooms: dict[str, RoomDef] = {}
    for room_id, r in raw["rooms"].items():
        rooms[str(room_id)] = RoomDef(
            id=str(room_id),
            name=str(r["name"]),
            description=str(r.get("description", "")),
            exits={str(k): str(v) for k, v in r.get("exits", {}).items()},
            locked={str(k): str(v) for k, v in r.get("locked", {}).items()},
            items=[str(i) for i in r.get("items", [])],
            hazard_damage=int(r.get("hazard_damage", 0)),
        )

    items: dict[str, ItemDef] = {}
    for item_id, it in raw["items"].items():
        unlocks_raw = it.get("unlocks")
        unlocks = (
            {"room": str(unlocks_raw["room"]), "direction": str(unlocks_raw["direction"])}
            if unlocks_raw
            else None
        )
        items[str(item_id)] = ItemDef(
            id=str(item_id),
            name=str(it["name"]),
            portable=bool(it.get("portable", True)),
            price=int(it.get("price", 0)),
            consumable=bool(it.get("consumable", False)),
            heal=int(it.get("heal", 0)),
            lights_beacon=bool(it.get("lights_beacon", False)),
            target=str(it["target"]) if it.get("target") else None,
            unlocks=unlocks,
            description=str(it.get("description", "")),
        )

    sk_raw = raw["shopkeeper"]
    shopkeeper = ShopkeeperDef(
        id=str(sk_raw["id"]),
        name=str(sk_raw.get("name", sk_raw["id"].title())),
        room=str(sk_raw["room"]),
        personality=str(sk_raw.get("personality", "")),
        stock={str(k): int(v) for k, v in sk_raw.get("stock", {}).items()},
        buys_at=str(sk_raw.get("buys_at", "half price, rounded down")),
    )

    win_raw = raw["win"]
    win = WinDef(
        room=str(win_raw["room"]),
        flag=str(win_raw["requires"]["flag"]),
    )

    world = WorldConfig(
        start=start,
        rooms=rooms,
        items=items,
        shopkeeper=shopkeeper,
        win=win,
    )
    _validate_world(world)
    return world


def _validate_world(world: WorldConfig) -> None:
    """Verify static world integrity and item conservation at startup."""
    if world.start.room not in world.rooms:
        raise ValueError(f"Start room {world.start.room!r} not in rooms")
    if world.shopkeeper.room not in world.rooms:
        raise ValueError(f"Shopkeeper room {world.shopkeeper.room!r} not in rooms")
    if world.win.room not in world.rooms:
        raise ValueError(f"Win room {world.win.room!r} not in rooms")

    seen: list[str] = []
    for room in world.rooms.values():
        for direction, dest in room.exits.items():
            if dest not in world.rooms:
                raise ValueError(f"Room {room.id} exit {direction} -> unknown room {dest}")
        for direction, key_id in room.locked.items():
            if direction not in room.exits:
                raise ValueError(f"Room {room.id} locked exit {direction} not in exits")
            if key_id not in world.items:
                raise ValueError(f"Room {room.id} locked key {key_id} not in items")
        seen.extend(room.items)
    seen.extend(world.start.inventory)
    seen.extend(world.shopkeeper.stock.keys())

    if len(seen) != len(set(seen)):
        raise ValueError("Duplicate initial item placement detected in world.yaml")
    if set(seen) != set(world.items.keys()):
        missing = set(world.items.keys()) - set(seen)
        extra = set(seen) - set(world.items.keys())
        raise ValueError(f"Item mismatch in world.yaml: missing={missing}, unknown={extra}")

