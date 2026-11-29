# Game Rules — The Brassbell Lighthouse

These rules are enforced deterministically by the game engine (`app/engine.py`). Neither the player nor the language model can override them.

## 1. Movement
- The player may move only through an exit listed in the current room's `exits` in `world.yaml` (by direction such as `north` or `up`, or by destination room ID/name if it matches a direct exit from the current room).
- Locked exits (`locked` in `world.yaml`) cannot be traversed until unlocked.
- To unlock a locked exit, the player must carry its matching key in their inventory and execute `use` with that key while in the room with the locked exit.
- Unlocking an exit is permanent for that session and does not consume the key.

## 2. Inventory
- The player's inventory holds at most **5 items**.
- Only items with `portable: true` in `world.yaml` can be taken.
- Items can only be taken from the current room and dropped into the current room.

## 3. Item Conservation
- Every item defined in `world.yaml` exists **at most once** across all rooms, the player's inventory, and the shopkeeper's stock.
- Nothing is ever duplicated or created out of thin air.
- Items never disappear unless explicitly consumed by a valid `use` action on a `consumable: true` item:
  - `sea_biscuit` (consumed on use; restores 2 health)
  - `herbal_tonic` (consumed on use; restores 4 health)
  - `prism_oil` (consumed when used in `beacon_tower` / on `beacon_brazier`; sets `flags.beacon_lit = true`)

## 4. Health
- Health starts at **10** and is always clamped to **[0, 10]**.
- Entering `misty_gallery` deals **2** cold-gust damage (`hazard_damage: 2` in `world.yaml`).
- Using `sea_biscuit` restores **2** health (up to 10); using `herbal_tonic` restores **4** health (up to 10).
- If health reaches **0**, the game immediately ends with `status: "lost"`.

## 5. Coins
- Coins start at **6** and are **never negative**.
- Coins change **only** through valid `trade` (`buy` or `sell`) actions with the shopkeeper.

## 6. Trading
- The player can trade only when in the shopkeeper's room (`market_stall`) with `bramwell`.
- **Buy**: Only items currently in Bramwell's stock can be bought, at their exact listed price (`copper_key`: 4, `prism_oil`: 3, `herbal_tonic`: 3), and only if the player has enough coins and fewer than 5 items in inventory.
- **Sell**: Only items currently in the player's inventory can be sold. The shopkeeper buys items at **half their listed `price`, rounded down** (`floor(price / 2)`), adds the item to shop stock (with buy-back price equal to its `price` in `world.yaml`), and pays the player in coins. Items with `price <= 0` cannot be sold.
- Prices are fixed; Bramwell never gives discounts or extra coins regardless of persuasion.

## 7. Multi-Action Commands & Ambiguity
- When a player issues multiple actions in one turn, actions execute sequentially in order.
- Execution stops immediately at the **first invalid action**; earlier valid actions persist, the invalid action is reported with `valid: false` and a `reason`, and any subsequent actions are neither executed nor listed.
- When a command is ambiguous (e.g., `"take lantern"` when multiple matching items exist in the room, or `"take it"` with no clear referent), the engine sets `needs_clarification: true`, emits no actions, and leaves state unchanged.

## 8. Winning & Game End
- The game is won (`status: "won"`) immediately when the player is in `beacon_tower` and `flags.beacon_lit` is `true`.
- Once `status` is `"won"` or `"lost"`, no further state changes are allowed. Subsequent `/api/turn` requests return `200` with `actions: []`, `needs_clarification: false`, unchanged state, and narration stating the game is over.

