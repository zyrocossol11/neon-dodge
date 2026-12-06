"""
missions.py — mission tracking, progression, reward crediting, and rotation.

Missions come in two flavours, distinguished by their `metric`:

    PER-RUN     e.g. "Score 2,500 points", "Dash 40 times in one run"
                Progress = best single-run value ever achieved. Never decreases
                across runs (a bad run can't undo a good one).

    CUMULATIVE  e.g. "Collect 10,000 coins (lifetime)", "Play 25 runs"
                Progress = the current lifetime total in the save. Missions
                here can auto-complete the first time check_progress() runs if
                the player already exceeds the target.

Progress is updated by check_progress(save, run_metrics). The game can call it
mid-run (e.g. once per second) to pop toasts, and MUST call it once at end of
run. Completed missions are credited and replaced immediately.

Public API
----------
    ensure_missions(save)               -> list of active missions
    generate_mission(save)              -> new mission dict
    check_progress(save, run_metrics)   -> list of completed mission dicts
    mission_label(m)                    -> formatted display text
    mission_progress_ratio(m)           -> 0.0 .. 1.0
"""

import random
from config import MISSION_TEMPLATES, MISSION_SLOTS


# Mapping from mission.metric -> which save key holds the lifetime value.
# Anything NOT here is treated as a per-run metric.
_CUMULATIVE_SAVE_KEYS = {
    "total_coins": "lifetime_coins",
    "total_runs":  "total_runs",
}

_TEMPLATE_BY_ID = {t["id"]: t for t in MISSION_TEMPLATES}


# ----------------------------------------------------------------- helpers
def _pick_target(template, save):
    """Choose a target tier scaled to the player's experience."""
    targets = template.get("targets") or [1]
    tier = min(len(targets) - 1, int(save.get("total_runs", 0)) // 20)
    return int(targets[tier])


def mission_label(m):
    try:
        return m["text"].format(n=m["target"])
    except Exception:
        return m["text"]


def mission_progress_ratio(m):
    target = max(1, int(m["target"]))
    return min(1.0, max(0.0, int(m["progress"]) / target))


# ----------------------------------------------------------------- generation
def generate_mission(save):
    """Create a fresh mission that isn't already active."""
    active_ids = {m.get("template_id") for m in save.get("missions", [])}
    candidates = [t for t in MISSION_TEMPLATES if t["id"] not in active_ids]
    if not candidates:
        candidates = list(MISSION_TEMPLATES)   # allow dupes if all active
    tpl = random.choice(candidates)
    return {
        "template_id": tpl["id"],
        "text":        tpl["text"],
        "metric":      tpl["metric"],
        "target":      _pick_target(tpl, save),
        "progress":    0,
        "reward":      int(tpl["reward"]),
    }


def ensure_missions(save):
    """Fill missing mission slots. Trims extras if MISSION_SLOTS shrank."""
    save.setdefault("missions", [])
    del save["missions"][MISSION_SLOTS:]
    while len(save["missions"]) < MISSION_SLOTS:
        save["missions"].append(generate_mission(save))
    return save["missions"]


# ----------------------------------------------------------------- progress
def check_progress(save, run_metrics):
    """Update all missions against current metrics.

    Returns a list of just-completed mission dicts (already credited and
    replaced). Call at end of every run — optionally once per second mid-run.
    """
    ensure_missions(save)
    completed = []

    for m in save["missions"]:
        metric = m.get("metric", "")

        if metric in _CUMULATIVE_SAVE_KEYS:
            save_key = _CUMULATIVE_SAVE_KEYS[metric]
            m["progress"] = int(save.get(save_key, 0))
        else:
            # per-run metric: best value in a single run wins
            best = int(run_metrics.get(metric, 0))
            m["progress"] = max(int(m.get("progress", 0)), best)

        if int(m["progress"]) >= int(m["target"]):
            completed.append(m)

    # Credit and replace (in-place so save["missions"] stays consistent)
    for m in completed:
        reward = int(m.get("reward", 0))
        save["coins"] = int(save.get("coins", 0)) + reward
        save["lifetime_coins"] = int(save.get("lifetime_coins", 0)) + reward
        try:
            save["missions"].remove(m)
        except ValueError:
            pass

    while len(save["missions"]) < MISSION_SLOTS:
        save["missions"].append(generate_mission(save))

    return completed


# ----------------------------------------------------------------- self-test
if __name__ == "__main__":
    from copy import deepcopy
    from config import DEFAULT_SAVE

    print("Testing missions.py ...")
    save = deepcopy(DEFAULT_SAVE)

    # --- fill slots, no duplicates
    ms = ensure_missions(save)
    assert len(ms) == MISSION_SLOTS
    assert len({m["template_id"] for m in ms}) == MISSION_SLOTS, "duplicate missions"

    # --- deterministic per-run completion
    save["missions"] = [
        {"template_id": "score", "text": "Score {n} points",
         "metric": "score", "target": 100, "progress": 0, "reward": 75},
    ]
    while len(save["missions"]) < MISSION_SLOTS:
        save["missions"].append(generate_mission(save))

    # 50/100: no completion
    completed = check_progress(save, {"score": 50})
    assert not completed, "should not complete at 50/100"
    score_m = next(m for m in save["missions"] if m["template_id"] == "score")
    assert score_m["progress"] == 50

    # Best-run semantics: a worse run doesn't reduce progress
    check_progress(save, {"score": 20})
    assert score_m["progress"] == 50, "worse run shrank progress"

    # 150/100: completes
    coins_before = save["coins"]
    completed = check_progress(save, {"score": 150})
    assert len(completed) == 1, f"expected 1 completion, got {len(completed)}"
    assert completed[0]["template_id"] == "score"
    assert save["coins"] == coins_before + 75, "reward not credited"
    # The specific dict object must be gone — the slot may have been refilled
    # with a new "score" mission by random chance, which is fine.
    assert not any(m is score_m for m in save["missions"]), \
        "completed mission not replaced"
    assert len(save["missions"]) == MISSION_SLOTS

    # --- cumulative completion auto-detects current save total
    # Overwrite ALL slots with controlled missions so nothing random can
    # accidentally complete when lifetime_coins changes.
    save["missions"] = [
        {"template_id": "total_coins", "text": "Collect {n} coins (lifetime)",
         "metric": "total_coins", "target": 1000, "progress": 0, "reward": 200},
        {"template_id": "score", "text": "Score {n} points",
         "metric": "score", "target": 999999, "progress": 0, "reward": 1},
        {"template_id": "score", "text": "Score {n} points",
         "metric": "score", "target": 999999, "progress": 0, "reward": 1},
    ]
    save["lifetime_coins"] = 500
    completed = check_progress(save, {})
    assert not completed, "500/1000 should not complete"

    save["lifetime_coins"] = 1000
    completed = check_progress(save, {})
    assert len(completed) == 1, "1000/1000 should complete"
    assert completed[0]["template_id"] == "total_coins"

    # --- mission_label helper
    m = {"text": "Score {n} points", "target": 5000}
    assert mission_label(m) == "Score 5000 points"

    # --- progress ratio
    m = {"progress": 500, "target": 1000}
    assert abs(mission_progress_ratio(m) - 0.5) < 1e-6

    print("  [OK] all assertions passed")
    print("Done.")