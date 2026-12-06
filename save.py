"""
save.py — persistence layer.

Everything the player owns across sessions lives in one JSON file. This module
guarantees:

  * a valid save always exists (defaults fill any missing/broken keys),
  * writes are atomic (write to .tmp, then rename),
  * legacy high-score files are migrated once on first run,
  * forward-compatible: unknown keys in the file are preserved,
  * new fields added to DEFAULT_SAVE later appear automatically on old saves.

Public API
----------
    load_save()                -> dict
    write_save(data)           -> bool
    reset_save()               -> dict (fresh default)
    merge_with_defaults(saved) -> dict

    add_coins(save, n)
    spend_coins(save, n)       -> bool
    unlock_achievement(save, id) -> bool  (True if newly unlocked)
    record_score(save, score)  -> int  (rank 1..10, or 0 if not top-10)
    is_new_high(save, score)   -> bool
"""

import json
import os
import shutil
import time
from copy import deepcopy

from config import DEFAULT_SAVE, SAVE_FILE, LEGACY_HS_FILE, LEGACY_SAVE_FILE


# ---------------------------------------------------------------- internals
def _deep_merge(base, override):
    """Merge `override` onto `base`; override wins, base fills gaps.

    - dicts merge recursively (so new default keys appear on old saves)
    - lists and scalars are taken from override when present
    """
    if not isinstance(base, dict) or not isinstance(override, dict):
        return deepcopy(override) if override is not None else deepcopy(base)
    out = deepcopy(base)
    for k, v in override.items():
        if k in out and isinstance(out[k], dict) and isinstance(v, dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def _valid(data):
    """Coarse structural check — is this plausibly a save file?"""
    if not isinstance(data, dict):
        return False
    for k in ("coins", "upgrades", "settings", "missions"):
        if k not in data:
            return False
    return True


def _backup_corrupt():
    """If the save file exists but is unreadable, copy it aside for forensics."""
    try:
        if os.path.isfile(SAVE_FILE):
            dst = "%s.corrupt.%d" % (SAVE_FILE, int(time.time()))
            shutil.copy2(SAVE_FILE, dst)
    except Exception:
        pass


def _migrate_version(saved):
    """Apply version-specific fixups. Currently v1 is the only version."""
    v = int(saved.get("version", 0))
    # Future: if v < 2: transform...
    saved["version"] = int(DEFAULT_SAVE["version"])
    return saved


def _migrate_legacy():
    """Read old neon_dodge_highscore.json -> partial save dict, or None."""
    try:
        if not os.path.isfile(LEGACY_HS_FILE):
            return None
        with open(LEGACY_HS_FILE, "r") as f:
            old = json.load(f)
        high = int(old.get("high", 0)) if isinstance(old, dict) else 0
        if high <= 0:
            return None
        return {"high_score": high}
    except Exception:
        return None


# ---------------------------------------------------------------- public
def merge_with_defaults(saved):
    """Ensure every key in DEFAULT_SAVE exists in `saved`."""
    return _deep_merge(DEFAULT_SAVE, saved or {})


def _migrate_legacy_save_path():
    """If the new path is empty but the old CWD-relative save exists, move it."""
    try:
        if os.path.isfile(SAVE_FILE):
            return
        if os.path.isfile(LEGACY_SAVE_FILE):
            import shutil
            shutil.copy2(LEGACY_SAVE_FILE, SAVE_FILE)
            print(f"[save] migrated {LEGACY_SAVE_FILE} -> {SAVE_FILE}")
    except Exception as e:
        print("[save] migration failed:", e)


def load_save():
    """Load save from disk. Never returns None."""
    _migrate_legacy_save_path()
    data = None
    if os.path.isfile(SAVE_FILE):
        try:
            with open(SAVE_FILE, "r") as f:
                data = json.load(f)
            if not _valid(data):
                _backup_corrupt()
                data = None
        except Exception:
            _backup_corrupt()
            data = None

    if data is None:
        legacy = _migrate_legacy()
        data = legacy if legacy else {}

    data = merge_with_defaults(data)
    data = _migrate_version(data)

    # Fix accidental NaN/None where ints are expected (defensive)
    for key in ("coins", "lifetime_coins", "total_runs", "high_score"):
        try:
            data[key] = int(data.get(key, 0))
        except Exception:
            data[key] = 0

    return data


def write_save(data):
    """Atomically persist `data`. Returns True on success."""
    tmp = SAVE_FILE + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, SAVE_FILE)
        return True
    except Exception:
        try:
            if os.path.isfile(tmp):
                os.remove(tmp)
        except Exception:
            pass
        return False


def reset_save():
    """Delete the save file and return a fresh default."""
    try:
        if os.path.isfile(SAVE_FILE):
            os.remove(SAVE_FILE)
    except Exception:
        pass
    return deepcopy(DEFAULT_SAVE)


# ---------------------------------------------------------------- helpers
def add_coins(save, amount):
    """Credit coins to both spendable balance and lifetime stats."""
    amount = int(amount)
    if amount <= 0:
        return
    save["coins"] = int(save.get("coins", 0)) + amount
    save["lifetime_coins"] = int(save.get("lifetime_coins", 0)) + amount


def spend_coins(save, amount):
    """Attempt to deduct coins. Returns True if the purchase succeeded."""
    amount = int(amount)
    if amount < 0:
        return False
    if int(save.get("coins", 0)) < amount:
        return False
    save["coins"] = int(save.get("coins", 0)) - amount
    return True


def unlock_achievement(save, ach_id):
    """Add to unlocked set. Returns True only if it's newly unlocked."""
    owned = save.setdefault("achievements", [])
    if ach_id in owned:
        return False
    owned.append(ach_id)
    return True


def record_score(save, score):
    """Insert into top-10 leaderboard. Returns 1-based rank, or 0 if cut."""
    score = int(score)
    if score <= 0:
        return 0
    lb = save.setdefault("leaderboard", [])
    entry = {"score": score, "date": time.strftime("%Y-%m-%d %H:%M")}
    lb.append(entry)
    lb.sort(key=lambda e: int(e.get("score", 0)), reverse=True)
    del lb[10:]

    for i, e in enumerate(lb):
        if e is entry:
            return i + 1
    return 0


def is_new_high(save, score):
    """True if `score` beats the stored high_score."""
    return int(score) > int(save.get("high_score", 0))


# ---------------------------------------------------------------- self-test
if __name__ == "__main__":
    import tempfile as _tf
    SAVE_FILE = os.path.join(_tf.gettempdir(), "_neon_dodge_test_save.json")
    LEGACY_HS_FILE = os.path.join(_tf.gettempdir(), "_neon_dodge_test_legacy.json")
    LEGACY_SAVE_FILE = os.path.join(_tf.gettempdir(), "_neon_dodge_test_legacy_save.json")
    LEGACY_SAVE_FILE = os.path.join(_tf.gettempdir(), "_neon_dodge_test_legacy_save.json")
    LEGACY_SAVE_FILE = os.path.join(_tf.gettempdir(), "_neon_dodge_test_legacy_save.json")
    for _p in (SAVE_FILE, LEGACY_HS_FILE, LEGACY_SAVE_FILE, SAVE_FILE + ".tmp"):
        try: os.remove(_p)
        except FileNotFoundError: pass

    # Quick smoke test — run:  python save.py
    print("Testing save.py ...")
    s = load_save()
    print("  version      =", s["version"])
    print("  coins        =", s["coins"])
    print("  high_score   =", s["high_score"])
    print("  upgrades     =", {k: v for k, v in list(s["upgrades"].items())[:3]}, "...")

    add_coins(s, 100)
    assert s["coins"] >= 100, "add_coins failed"
    assert s["lifetime_coins"] >= 100, "lifetime not updated"

    spent = spend_coins(s, 50)
    assert spent, "spend_coins refused a valid spend"
    assert not spend_coins(s, 999999), "spend_coins over-spent"

    assert unlock_achievement(s, "first_dash"), "unlock returned False first time"
    assert not unlock_achievement(s, "first_dash"), "unlock returned True second time"

    rank = record_score(s, 12345)
    assert rank >= 1, "record_score didn't rank a high score"

    ok = write_save(s)
    assert ok, "write_save failed"

    s2 = load_save()
    assert s2["coins"] == s["coins"], "coins round-trip mismatch"
    assert "first_dash" in s2["achievements"], "achievement not persisted"
    assert s2["leaderboard"][0]["score"] == 12345, "leaderboard not persisted"

    for _p in (SAVE_FILE, LEGACY_HS_FILE, LEGACY_SAVE_FILE, SAVE_FILE + ".tmp"):
        try: os.remove(_p)
        except FileNotFoundError: pass

    print("  [OK] all assertions passed")
    print("Done.")