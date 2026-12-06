"""
shop.py — upgrade and character purchase logic. No UI here — returns plain
dicts the UI renders however it likes.

Every upgrade is defined in config.UPGRADES with `costs` (per tier) and
`effects` (base + per tier). A cost of -1 means "not purchasable at this tier"
(used to make some upgrades cap earlier than their effect list).

Public API
----------
    get_level(save, key)             -> int
    get_max_level(key)               -> int (count of purchasable tiers)
    is_maxed(save, key)              -> bool
    get_next_cost(save, key)         -> int | None
    can_afford(save, key)            -> bool
    purchase(save, key)              -> (ok, cost_paid, new_level)
    current_effect(save, key)        -> numeric value at current tier
    next_effect(save, key)           -> value at next tier, or None if maxed
    get_upgrade_info(save, key)      -> dict (everything a UI card needs)
    get_all_upgrades(save)           -> list[dict]

    purchase_character(save, id)     -> bool
    select_character(save, id)       -> bool
    get_active_character(save)       -> dict
    is_character_owned(save, id)     -> bool
"""

from config import UPGRADES, CHARACTERS


# ----------------------------------------------------------------- internals
def _find_character(char_id):
    for c in CHARACTERS:
        if c["id"] == char_id:
            return c
    return None


# ----------------------------------------------------------------- upgrades
def get_level(save, key):
    return int(save.get("upgrades", {}).get(key, 0))


def get_max_level(key):
    """Count of *purchasable* tiers (costs with value >= 0)."""
    if key not in UPGRADES:
        return 0
    return sum(1 for c in UPGRADES[key]["costs"] if int(c) >= 0)


def get_next_cost(save, key):
    """Cost to buy the next tier, or None if maxed / blocked."""
    if key not in UPGRADES:
        return None
    lvl = get_level(save, key)
    costs = UPGRADES[key]["costs"]
    if lvl >= len(costs):
        return None
    cost = int(costs[lvl])
    if cost < 0:
        return None
    return cost


def is_maxed(save, key):
    return get_next_cost(save, key) is None


def can_afford(save, key):
    cost = get_next_cost(save, key)
    return cost is not None and int(save.get("coins", 0)) >= cost


def purchase(save, key):
    """Attempt to buy the next tier. Returns (ok, cost_paid, new_level)."""
    cost = get_next_cost(save, key)
    if cost is None:
        return False, 0, get_level(save, key)
    if int(save.get("coins", 0)) < cost:
        return False, 0, get_level(save, key)

    save["coins"] = int(save["coins"]) - cost
    save.setdefault("upgrades", {})
    new_lvl = get_level(save, key) + 1
    save["upgrades"][key] = new_lvl
    return True, cost, new_lvl


def current_effect(save, key):
    if key not in UPGRADES:
        return None
    lvl = get_level(save, key)
    effects = UPGRADES[key]["effects"]
    return effects[min(lvl, len(effects) - 1)]


def next_effect(save, key):
    if key not in UPGRADES or is_maxed(save, key):
        return None
    lvl = get_level(save, key)
    effects = UPGRADES[key]["effects"]
    return effects[min(lvl + 1, len(effects) - 1)]


def get_upgrade_info(save, key):
    if key not in UPGRADES:
        return None
    cfg = UPGRADES[key]
    lvl = get_level(save, key)
    maxed = is_maxed(save, key)
    return {
        "key":            key,
        "label":          cfg["label"],
        "desc":           cfg["desc"],
        "icon":           cfg["icon"],
        "level":          lvl,
        "max_level":      get_max_level(key),
        "is_maxed":       maxed,
        "next_cost":      get_next_cost(save, key),
        "can_afford":     can_afford(save, key),
        "current_effect": current_effect(save, key),
        "next_effect":    next_effect(save, key),
    }


def get_all_upgrades(save):
    return [get_upgrade_info(save, k) for k in UPGRADES]


# ----------------------------------------------------------------- characters
def is_character_owned(save, char_id):
    return char_id in save.get("characters_owned", [])


def purchase_character(save, char_id):
    char = _find_character(char_id)
    if char is None or is_character_owned(save, char_id):
        return False
    cost = int(char["cost"])
    if int(save.get("coins", 0)) < cost:
        return False
    save["coins"] = int(save["coins"]) - cost
    save.setdefault("characters_owned", []).append(char_id)
    return True


def select_character(save, char_id):
    if not is_character_owned(save, char_id):
        return False
    save["character"] = char_id
    return True


def get_active_character(save):
    cid = save.get("character", "default")
    char = _find_character(cid)
    return char if char else CHARACTERS[0]


# ----------------------------------------------------------------- self-test
if __name__ == "__main__":
    from copy import deepcopy
    from config import DEFAULT_SAVE, UPGRADES, CHARACTERS

    print("Testing shop.py ...")
    save = deepcopy(DEFAULT_SAVE)
    save["coins"] = 10_000

    # --- levels start at 0
    for k in UPGRADES:
        assert get_level(save, k) == 0, f"{k} should start at level 0"

    # --- move_speed: 4 tiers -> 4 max level
    assert get_max_level("move_speed") == 4
    assert not is_maxed(save, "move_speed")
    assert get_next_cost(save, "move_speed") == 50
    assert current_effect(save, "move_speed") == 0
    assert next_effect(save, "move_speed") == 30

    # --- purchase move_speed tier 1
    ok, cost, lvl = purchase(save, "move_speed")
    assert ok and cost == 50 and lvl == 1
    assert save["coins"] == 10_000 - 50
    assert current_effect(save, "move_speed") == 30
    assert next_effect(save, "move_speed") == 70

    # --- dash_charges: cost list has a -1 blocking tier 4 -> max level 3
    assert get_max_level("dash_charges") == 3
    for _ in range(3):
        assert purchase(save, "dash_charges")[0]
    assert is_maxed(save, "dash_charges"), "dash_charges should cap at level 3"
    assert get_next_cost(save, "dash_charges") is None

    # --- cannot purchase when broke
    save["coins"] = 0
    ok, cost, lvl_before = purchase(save, "magnet")
    assert not ok and cost == 0

    # --- get_upgrade_info returns everything the UI needs
    save["coins"] = 500
    info = get_upgrade_info(save, "magnet")
    for field in ("key", "label", "desc", "icon", "level", "max_level",
                  "is_maxed", "next_cost", "can_afford",
                  "current_effect", "next_effect"):
        assert field in info, f"upgrade info missing {field}"
    assert info["can_afford"] is True, "should afford magnet tier 1 at 500 coins"

    # --- get_all_upgrades covers every key
    all_up = get_all_upgrades(save)
    assert len(all_up) == len(UPGRADES)
    assert {u["key"] for u in all_up} == set(UPGRADES.keys())

    # --- characters
    starter = CHARACTERS[0]
    assert is_character_owned(save, starter["id"]), "starter should be owned"
    assert not purchase_character(save, starter["id"]), "cannot re-buy starter"

    paid_char = next(c for c in CHARACTERS if c["cost"] > 0)
    save["coins"] = int(paid_char["cost"]) + 100
    assert purchase_character(save, paid_char["id"])
    assert is_character_owned(save, paid_char["id"])
    assert save["coins"] == 100
    assert not purchase_character(save, paid_char["id"]), "already owned"

    assert select_character(save, paid_char["id"])
    assert get_active_character(save)["id"] == paid_char["id"]

    assert not select_character(save, "does_not_exist")

    # --- broken state falls back to first character
    save["character"] = "unknown"
    assert get_active_character(save)["id"] == CHARACTERS[0]["id"]

    print("  [OK] all assertions passed")
    print("Done.")