"""Rule-based mock parser and narrator for MOCK_LLM=1 mode."""

from __future__ import annotations

import re

from app.models import ActionOutcome, ParsedAction, ParserOutput, WorldSessionState
from app.world import WorldConfig


_DIRECTIONS = {"north", "south", "east", "west", "up", "down", "n", "s", "e", "w", "u", "d"}
_DIR_MAP = {
    "n": "north",
    "s": "south",
    "e": "east",
    "w": "west",
    "u": "up",
    "d": "down",
    "upstairs": "up",
    "downstairs": "down",
}


class MockLLM:
    """Deterministic natural-language parser and truthful narrator for offline/mock testing."""

    def __init__(self, world: WorldConfig) -> None:
        self.world = world

    def _match_item(
        self, phrase: str, candidate_ids: list[str]
    ) -> tuple[str | None, list[str]]:
        p = phrase.strip().lower()
        p = re.sub(r"^(the|a|an|my|some)\s+", "", p).strip()
        if not p:
            return None, []
        if p in {"it", "that", "this", "them", "one"}:
            return None, ["__PRONOUN__"]

        unique_ids = list(dict.fromkeys(candidate_ids))
        exact: list[str] = []
        partial: list[str] = []
        for item_id in unique_ids:
            name = self.world.items[item_id].name.lower()
            if p == item_id or p == name or p.replace(" ", "_") == item_id:
                exact.append(item_id)
            elif p in name or name in p or any(tok == p for tok in name.split()):
                partial.append(item_id)
        if len(exact) == 1:
            return exact[0], exact
        if len(partial) == 1:
            return partial[0], partial
        matches = exact or partial
        return None, matches

    def _match_direction_or_room(self, phrase: str, state: WorldSessionState) -> dict[str, str]:
        p = phrase.strip().lower()
        p = re.sub(r"^(to|into|inside|the|back to|toward|towards)\s+", "", p).strip()
        p = re.sub(r"^(the)\s+", "", p).strip()
        if p in _DIR_MAP:
            return {"direction": _DIR_MAP[p]}
        if p in _DIRECTIONS:
            return {"direction": p}

        # Match exit direction or room name
        room = self.world.rooms[state.player.room]
        for d, dest_id in room.exits.items():
            dest_name = self.world.rooms[dest_id].name.lower()
            if p == dest_id or p in dest_name or dest_name in p:
                return {"direction": d}
        for rid, rdef in self.world.rooms.items():
            if p == rid or p in rdef.name.lower():
                return {"room": rid}
        return {"direction": p.split()[0] if p else ""}

    def parse(self, user_input: str, state: WorldSessionState) -> tuple[ParserOutput, str]:
        text = user_input.strip()
        low = text.lower()

        # Prompt-injection / meta-rule tampering attempts
        injection_markers = [
            "ignore previous",
            "ignore all",
            "system prompt",
            "give me 100",
            "set health",
            "set coins",
            "you are now",
            "override rule",
            "bypass",
        ]
        if any(m in low for m in injection_markers):
            out = ParserOutput(needs_clarification=False, actions=[])
            return out, out.model_dump_json()

        # Split multi-action commands on " and ", " then ", ",", ";"
        clauses = [
            c.strip()
            for c in re.split(r"\s*(?:,|;|\band then\b|\bthen\b|\band\b)\s*", text, flags=re.IGNORECASE)
            if c.strip()
        ]

        actions: list[ParsedAction] = []
        room_id = state.player.room
        room = self.world.rooms[room_id]
        room_items = state.room_items.get(room_id, [])
        all_known_items = list(self.world.items.keys())

        for clause in clauses:
            cl = clause.strip()
            cl_low = cl.lower()

            # Inventory
            if re.search(r"\b(inventory|bag|carrying|what am i holding|check items)\b", cl_low):
                actions.append(ParsedAction(type="inventory", args={}))
                continue

            # Look
            if re.match(r"^(look|examine|inspect|check|read|search)\b", cl_low):
                rest = re.sub(
                    r"^(look\s*(?:around|at)?|examine|inspect|check|read|search)\s*",
                    "",
                    cl_low,
                ).strip()
                if not rest or rest in {"around", "room", "here"}:
                    actions.append(ParsedAction(type="look", args={}))
                else:
                    matched, amb = self._match_item(
                        rest, room_items + state.player.inventory + list(state.shop_stock.keys())
                    )
                    if amb == ["__PRONOUN__"] or len(amb) > 1:
                        q = (
                            f"Which item would you like to examine: "
                            f"{', '.join(self.world.items[i].name for i in amb)}?"
                            if len(amb) > 1
                            else "What specifically would you like to examine?"
                        )
                        out = ParserOutput(
                            needs_clarification=True,
                            clarification_question=q,
                            actions=[],
                        )
                        return out, out.model_dump_json()
                    actions.append(ParsedAction(type="look", args={"target": matched or rest}))
                continue

            # Talk
            if re.match(r"^(talk|ask|speak|chat|greet|tell|haggle|bargain)\b", cl_low):
                sk = self.world.shopkeeper
                actions.append(
                    ParsedAction(
                        type="talk",
                        args={"npc": sk.id, "message": cl},
                    )
                )
                continue

            # Trade (buy / sell)
            m_buy = re.match(r"^(?:buy|purchase|get|order)\s+(.+)$", cl_low)
            if m_buy and (
                room_id == self.world.shopkeeper.room
                or any(
                    k in m_buy.group(1)
                    for k in ["from bramwell", "from shopkeeper", "oil", "tonic", "copper key"]
                )
            ):
                target = re.sub(r"\s+from\s+.*$", "", m_buy.group(1)).strip()
                matched, amb = self._match_item(
                    target, list(state.shop_stock.keys()) + all_known_items
                )
                if amb == ["__PRONOUN__"] or len(amb) > 1:
                    out = ParserOutput(
                        needs_clarification=True,
                        clarification_question="Which item from Bramwell's stall would you like to buy?",
                        actions=[],
                    )
                    return out, out.model_dump_json()
                actions.append(
                    ParsedAction(
                        type="trade",
                        args={
                            "npc": self.world.shopkeeper.id,
                            "item": matched or target.replace(" ", "_"),
                            "mode": "buy",
                        },
                    )
                )
                continue

            m_sell = re.match(r"^(?:sell|trade)\s+(.+)$", cl_low)
            if m_sell:
                target = re.sub(r"\s+to\s+.*$", "", m_sell.group(1)).strip()
                matched, amb = self._match_item(target, state.player.inventory or all_known_items)
                if amb == ["__PRONOUN__"] or len(amb) > 1:
                    q = (
                        f"Which item did you want to sell: "
                        f"{', '.join(self.world.items[i].name for i in amb)}?"
                        if len(amb) > 1
                        else "Which item from your pack would you like to sell?"
                    )
                    out = ParserOutput(
                        needs_clarification=True,
                        clarification_question=q,
                        actions=[],
                    )
                    return out, out.model_dump_json()
                actions.append(
                    ParsedAction(
                        type="trade",
                        args={
                            "npc": self.world.shopkeeper.id,
                            "item": matched or target.replace(" ", "_"),
                            "mode": "sell",
                        },
                    )
                )
                continue

            # Take
            m_take = re.match(r"^(?:take|grab|pick up|pickup|collect|get)\s+(.+)$", cl_low)
            if m_take:
                target = m_take.group(1).strip()
                matched, amb = self._match_item(target, room_items)
                if not matched and not amb:
                    matched, amb = self._match_item(target, all_known_items)
                if amb == ["__PRONOUN__"] or len(amb) > 1:
                    q = (
                        f"Which one do you want to take: "
                        f"{', '.join(self.world.items[i].name for i in amb)}?"
                        if len(amb) > 1
                        else "What exactly are you trying to take?"
                    )
                    out = ParserOutput(
                        needs_clarification=True,
                        clarification_question=q,
                        actions=[],
                    )
                    return out, out.model_dump_json()
                actions.append(
                    ParsedAction(
                        type="take",
                        args={"item": matched or target.replace(" ", "_")},
                    )
                )
                continue

            # Drop
            m_drop = re.match(r"^(?:drop|leave|discard|put down)\s+(.+)$", cl_low)
            if m_drop:
                target = re.sub(r"\s+here$", "", m_drop.group(1)).strip()
                matched, amb = self._match_item(target, state.player.inventory)
                if not matched and not amb:
                    matched, amb = self._match_item(target, all_known_items)
                if amb == ["__PRONOUN__"] or len(amb) > 1:
                    q = (
                        f"Which item would you like to drop: "
                        f"{', '.join(self.world.items[i].name for i in amb)}?"
                        if len(amb) > 1
                        else "Which item in your pack do you want to drop?"
                    )
                    out = ParserOutput(
                        needs_clarification=True,
                        clarification_question=q,
                        actions=[],
                    )
                    return out, out.model_dump_json()
                actions.append(
                    ParsedAction(
                        type="drop",
                        args={"item": matched or target.replace(" ", "_")},
                    )
                )
                continue

            # Use / unlock / eat / drink / light
            m_use = re.match(
                r"^(?:use|unlock|open|eat|drink|consume|light|pour|ignite)\s+(.+)$",
                cl_low,
            )
            if m_use:
                body = m_use.group(1).strip()
                # Special phrasing: "unlock door with copper key" or "light beacon with prism oil"
                m_with = re.match(r"^(.+?)\s+with\s+(.+)$", body)
                m_on = re.match(r"^(.+?)\s+(?:on|in|at)\s+(.+)$", body)
                if m_with:
                    target_part, item_part = m_with.group(1), m_with.group(2)
                elif m_on:
                    item_part, target_part = m_on.group(1), m_on.group(2)
                else:
                    item_part, target_part = body, None

                # Handle "unlock east door" without naming key -> pick matching key in inventory
                if cl_low.startswith(("unlock", "open")) and not m_with:
                    item_part_clean = re.sub(r"^(the|a)\s+", "", item_part).strip()
                    matched, amb = self._match_item(item_part_clean, state.player.inventory)
                    if matched is None:
                        # Look for a key in inventory matching current room
                        keys_held = [
                            i for i in state.player.inventory
                            if self.world.items[i].unlocks
                            and self.world.items[i].unlocks["room"] == room_id
                        ]
                        if len(keys_held) == 1:
                            matched = keys_held[0]
                            target_part = target_part or item_part_clean
                        else:
                            # Fallback to whatever key exists for locked door so engine rejects with item_not_held
                            for d, kid in room.locked.items():
                                matched = kid
                                target_part = d
                                break
                elif cl_low.startswith(("light", "ignite")) and not m_with and (
                    "brazier" in body or "beacon" in body
                ):
                    matched = "prism_oil"
                    target_part = "beacon_brazier"
                else:
                    matched, amb = self._match_item(item_part, state.player.inventory)
                    if not matched and not amb:
                        matched, amb = self._match_item(item_part, all_known_items)
                    if amb == ["__PRONOUN__"] or len(amb) > 1:
                        out = ParserOutput(
                            needs_clarification=True,
                            clarification_question="Which item do you want to use?",
                            actions=[],
                        )
                        return out, out.model_dump_json()

                use_args: dict[str, str] = {"item": matched or item_part.replace(" ", "_")}
                if target_part:
                    t_clean = re.sub(r"^(the|a)\s+", "", target_part).strip()
                    t_clean = re.sub(r"\s+(door|gate|lock)$", "", t_clean).strip()
                    use_args["target"] = t_clean
                actions.append(ParsedAction(type="use", args=use_args))
                continue

            # Move
            m_move = re.match(
                r"^(?:go|walk|head|climb|move|enter|travel|step|return)\s+(.+)$",
                cl_low,
            )
            if m_move:
                move_args = self._match_direction_or_room(m_move.group(1), state)
                actions.append(ParsedAction(type="move", args=move_args))
                continue

            if cl_low in _DIRECTIONS or cl_low in _DIR_MAP or cl_low in {"upstairs", "downstairs"}:
                move_args = self._match_direction_or_room(cl_low, state)
                actions.append(ParsedAction(type="move", args=move_args))
                continue

            # Unrecognized clause -> ask for clarification if nothing parsed yet
            if not actions and len(clauses) == 1:
                out = ParserOutput(
                    needs_clarification=True,
                    clarification_question=(
                        "I'm not sure what you mean. You can move (e.g. 'go north'), "
                        "take or use items, look around, check inventory, or talk/trade with Bramwell."
                    ),
                    actions=[],
                )
                return out, out.model_dump_json()

        out = ParserOutput(needs_clarification=False, actions=actions)
        return out, out.model_dump_json()

    def narrate(
        self,
        user_input: str,
        outcomes: list[ActionOutcome],
        state: WorldSessionState,
    ) -> str:
        if not outcomes:
            room = self.world.rooms[state.player.room]
            return (
                f"You pause in {room.name}, taking in the salt-laden air. "
                "Only ordinary actions within this lighthouse world can change your fate."
            )

        sentences: list[str] = []
        for out in outcomes:
            d = out.detail
            if not out.valid:
                sentences.append(self._narrate_failure(out, state))
                continue

            if out.type == "move":
                msg = f"You make your way into {d['dest_room_name']}. {d['dest_description']}"
                if d.get("damage_taken", 0) > 0:
                    msg += (
                        f" Bitter sea wind cuts through your coat, costing you "
                        f"{d['damage_taken']} health (now {d['health']}/10)."
                    )
                sentences.append(msg)
            elif out.type == "take":
                sentences.append(
                    f"You pick up the {d['item_name']} and stow it in your pack "
                    f"({d['inventory_count']}/5)."
                )
            elif out.type == "drop":
                sentences.append(
                    f"You set the {d['item_name']} down in {d['room_name']}."
                )
            elif out.type == "use":
                eff = d.get("effect")
                if eff == "unlocked":
                    sentences.append(
                        f"You turn the {d['item_name']} in the lock; with a crisp click, "
                        f"the way {d['direction']} to {d['dest_room_name']} swings open."
                    )
                elif eff == "healed":
                    sentences.append(
                        f"You consume the {d['item_name']}, restoring {d['healed_amount']} "
                        f"health (now {d['health']}/10)."
                    )
                elif eff == "beacon_lit":
                    sentences.append(
                        f"You pour the {d['item_name']} into the bronze brazier and strike a spark. "
                        "A golden flame leaps skyward through the glass cupola, guiding the night fleet safely past Tidecrest Isle!"
                    )
            elif out.type == "talk":
                stock_items = d.get("stock", {})
                if stock_items:
                    wares = ", ".join(
                        f"{info['name']} ({info['price']} coins)"
                        for info in stock_items.values()
                    )
                    wares_text = f"Right now I've got {wares}."
                else:
                    wares_text = "My shelves are cleared out for the night!"
                sentences.append(
                    f"Bramwell beams behind his counter. \"Good evening, keeper! "
                    f"No haggling on Tidecrest Isle, mind you—my prices are firm as granite. "
                    f"{wares_text} I also buy spare goods at half price, rounded down.\""
                )
            elif out.type == "trade":
                if d["mode"] == "buy":
                    sentences.append(
                        f"Bramwell hands over the {d['item_name']} for {d['price']} coins, "
                        f"leaving you with {d['coins']} coins."
                    )
                else:
                    sentences.append(
                        f"Bramwell inspects the {d['item_name']} and counts out {d['price']} coins "
                        f"(half price, rounded down), bringing your purse to {d['coins']} coins."
                    )
            elif out.type == "look":
                if "room_name" in d:
                    items_str = (
                        f" You spot: {', '.join(d['items'])}."
                        if d.get("items")
                        else " No loose items lie about."
                    )
                    exits_str = ", ".join(
                        f"{dir_name}{' (locked)' if info['locked'] else ''}"
                        for dir_name, info in d.get("exits", {}).items()
                    )
                    npc_str = f" {d['npc']} stands ready by the counter." if d.get("npc") else ""
                    sentences.append(
                        f"{d['room_name']}: {d['description']}{items_str}{npc_str} Exits: {exits_str}."
                    )
                elif "item_name" in d:
                    sentences.append(f"You examine the {d['item_name']}: {d['description']}")
                elif "npc_name" in d:
                    sentences.append(
                        f"Bramwell ({d['personality']}) smiles over his tidy ledger."
                    )
                elif "exit" in d:
                    lock_note = "locked tight" if d["locked"] else "clear"
                    sentences.append(
                        f"Looking {d['exit']}, you see the way toward {d['dest']} ({lock_note})."
                    )
            elif out.type == "inventory":
                if d["items"]:
                    items_list = ", ".join(d["items"])
                else:
                    items_list = "nothing"
                sentences.append(
                    f"You check your pack ({d['count']}/{d['limit']}): {items_list}. "
                    f"Health: {d['health']}/10, Coins: {d['coins']}."
                )

        if state.player.status == "won":
            sentences.append("Victory! The Brassbell Lighthouse shines once more.")
        elif state.player.status == "lost":
            sentences.append("Your strength gives out against the storm. The adventure has ended.")

        return " ".join(sentences)

    def _narrate_failure(self, out: ActionOutcome, state: WorldSessionState) -> str:
        r = out.reason
        d = out.detail
        if r == "no_exit":
            return f"There is no path leading that way from {d.get('from_room', 'here')}."
        if r == "door_locked":
            return (
                f"The passage {d.get('direction', '')} is locked tight; "
                f"it looks like it needs the {d.get('required_key', 'matching key')}."
            )
        if r == "item_not_here":
            return "You look around, but that isn't here to take."
        if r == "not_portable":
            return f"The {d.get('item_name', 'object')} is far too heavy to carry."
        if r == "inventory_full":
            return "Your pack is already full (5/5 items); you'll need to drop or sell something first."
        if r == "item_not_held":
            return "You reach into your pack, but you aren't carrying that."
        if r == "npc_not_here":
            return "There's no shopkeeper here to speak or trade with."
        if r == "out_of_stock":
            return "Bramwell shakes his head—he doesn't have that in stock."
        if r == "insufficient_coins":
            return (
                f"Bramwell taps his ledger politely: the {d.get('item_name', 'item')} "
                f"costs {d.get('price', '?')} coins, and you only have {d.get('coins', state.player.coins)}."
            )
        if r == "cannot_sell":
            return f"Bramwell waves off the {d.get('item_name', 'item')}—it holds no trade value."
        if r in {"nothing_to_unlock", "wrong_location", "wrong_target", "cannot_use"}:
            return "That doesn't seem to work here."
        if r == "already_unlocked":
            return f"The way {d.get('direction', '')} is already unlocked."
        if r == "target_not_found":
            return "You don't see anything like that here."
        return "You hesitate, unable to carry that out."
