"""
debug.py — developer utilities, self-test runner, config validator.

Commands
--------
    python debug.py check            Verify files, imports, and config consistency.
    python debug.py test             Run every module's self-test block.
    python debug.py smoke            Boot the game headless for 5 seconds.
    python debug.py all              check + test + smoke (recommended).
    python debug.py save [--path X]  Pretty-print the save file.
    python debug.py give N           Add N coins to the save.
    python debug.py unlock-all       Unlock all achievements + characters.
    python debug.py max-upgrades     Set every upgrade to max tier.
    python debug.py reset            Delete the save (asks confirmation).
    python debug.py cheats on|off    Toggle save["settings"]["debug_cheats"].
    python debug.py dump-config      Print balance-relevant config values.

Exit codes: 0 success * 1 check/test failed * 2 usage error.

Run this before every commit or PyInstaller build. Takes ~2 seconds.
"""

import os
os.environ["PYTHONIOENCODING"] = "utf-8"
os.environ["PYTHONUTF8"] = "1"
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass
import sys
import json
import time
import subprocess
import traceback

# Headless pygame for anything that needs it
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

# Windows CI (cp1252) can't encode [OK]/[FAIL] — force UTF-8 everywhere
import io as _io
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("PYTHONUTF8", "1")

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


# ---------------------------------------------------------------- module list
MODULES = [
    "config", "save", "visuals", "audio", "entities",
    "player", "missions", "shop", "ui", "game", "main",
]
REQUIRED_FILES  = [f"{m}.py" for m in MODULES]
TESTABLE_MODULES = [
    "save", "visuals", "audio", "entities",
    "player", "missions", "shop", "ui",
]


# ---------------------------------------------------------------- colors
def _c(t, code):
    return f"\033[{code}m{t}\033[0m" if sys.stdout.isatty() else t
def _green(t):  return _c(t, "32")
def _red(t):    return _c(t, "31")
def _yellow(t): return _c(t, "33")
def _cyan(t):   return _c(t, "36")
def _dim(t):    return _c(t, "90")
def _bold(t):   return _c(t, "1")

def _ok(msg):   print(f"  {_green('[OK]')} {msg}")
def _fail(msg): print(f"  {_red('[FAIL]')} {msg}")
def _warn(msg): print(f"  {_yellow('!')} {msg}")
def _info(msg): print(f"  {_dim('*')} {msg}")


# ---------------------------------------------------------------- check
def cmd_check(_args=None):
        # 0. encoding pre-flight
    print(_cyan("\n[0/3] Encoding"))
    bad_enc = []
    for f in REQUIRED_FILES:
        p = os.path.join(HERE, f)
        if not os.path.isfile(p):
            continue
        with open(p, "rb") as fh:
            data = fh.read()
        if data.count(b"\x00") > 0:
            nulls = data.count(b'\x00')
            bad_enc.append((f, f"{nulls} null bytes"))
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as e:
            bad_enc.append((f, str(e)[:60]))
    if bad_enc:
        for f, why in bad_enc:
            _fail(f"{f}: {why}")
        _warn("  run:  python3 fix_encoding.py --fix")
        total_fails += len(bad_enc)
    else:
        _ok(f"{len(REQUIRED_FILES)} files valid UTF-8, no nulls")
    """Verify files, imports, and config consistency."""
    print(_bold("=== check ==="))
    total_fails = 0

    # 1. files
    print(_cyan("\n[1/3] Files"))
    for f in REQUIRED_FILES:
        if os.path.isfile(os.path.join(HERE, f)):
            _ok(f)
        else:
            _fail(f"{f}  (missing)")
            total_fails += 1

    # 2. imports — this is the hard gate
    print(_cyan("\n[2/3] Imports"))
    import_fails = 0
    for m in MODULES:
        try:
            __import__(m)
            _ok(m)
        except ImportError as e:
            _fail(f"{m}: missing dependency — {e}")
            if "numpy" in str(e):
                _warn("  install with:  pip install numpy")
            import_fails += 1
        except Exception as e:
            _fail(f"{m}: {e}")
            traceback.print_exc()
            import_fails += 1
    total_fails += import_fails
    if import_fails:
        print(_red("\naborting before config checks (imports broken)\n"))
        return 1

    # 3. config consistency
    print(_cyan("\n[3/3] Config consistency"))
    from config import (
        UPGRADES, MISSION_TEMPLATES, ACHIEVEMENTS, CHARACTERS,
        DEFAULT_SAVE, NEON_PALETTE, POWERUP_WEIGHTS,
    )

    KNOWN_METRICS = {
        "score", "run_coins", "run_near_misses", "run_dashes",
        "run_time", "run_overcharges", "run_gems", "score_no_dash",
        "total_coins", "total_runs",
    }

    # 3a. upgrades
    up_fails = 0
    for key, u in UPGRADES.items():
        if "costs" not in u or "effects" not in u:
            _fail(f"upgrade {key}: missing costs or effects")
            up_fails += 1
            continue
        if len(u["effects"]) != len(u["costs"]) + 1:
            _fail(f"upgrade {key}: effects ({len(u['effects'])}) "
                  f"!= costs ({len(u['costs'])}) + 1")
            up_fails += 1
        for c in u["costs"]:
            if not isinstance(c, int) or c < -1:
                _fail(f"upgrade {key}: invalid cost {c!r}")
                up_fails += 1
    if up_fails == 0:
        _ok(f"{len(UPGRADES)} upgrades consistent")
    total_fails += up_fails

    # 3b. mission metrics
    bad = {t.get("metric") for t in MISSION_TEMPLATES
           if t.get("metric") not in KNOWN_METRICS}
    if bad:
        for bm in bad:
            _fail(f"mission metric not known: {bm!r}")
            total_fails += 1
    else:
        _ok(f"{len(MISSION_TEMPLATES)} mission templates use valid metrics")

    # 3c. achievement ids unique
    ids = [a["id"] for a in ACHIEVEMENTS]
    if len(ids) != len(set(ids)):
        dupes = [i for i in set(ids) if ids.count(i) > 1]
        _fail(f"duplicate achievement ids: {dupes}")
        total_fails += 1
    else:
        _ok(f"{len(ACHIEVEMENTS)} achievements, all unique")

    # 3d. characters valid
    char_fails = 0
    cids = [c["id"] for c in CHARACTERS]
    if "default" not in cids:
        _fail("characters: missing 'default' starter")
        char_fails += 1
    if len(cids) != len(set(cids)):
        _fail("characters: duplicate ids")
        char_fails += 1
    if char_fails == 0:
        _ok(f"{len(CHARACTERS)} characters valid")
    total_fails += char_fails

    # 3e. DEFAULT_SAVE.upgrades matches UPGRADES keys
    if set(DEFAULT_SAVE["upgrades"].keys()) != set(UPGRADES.keys()):
        _fail("DEFAULT_SAVE.upgrades does not match UPGRADES keys")
        total_fails += 1
    else:
        _ok("DEFAULT_SAVE.upgrades matches UPGRADES")

    # 3f. palette valid RGB
    for c in NEON_PALETTE:
        if not (isinstance(c, tuple) and len(c) == 3
                and all(0 <= v <= 255 for v in c)):
            _fail(f"NEON_PALETTE: bad color {c!r}")
            total_fails += 1
            break

    # 3g. powerup weights
    if set(POWERUP_WEIGHTS.keys()) != {"gem", "shield", "slow", "mult"}:
        _fail(f"POWERUP_WEIGHTS unexpected keys: {set(POWERUP_WEIGHTS)}")
        total_fails += 1
    else:
        _ok("POWERUP_WEIGHTS keys OK")

    # summary
    print()
    if total_fails == 0:
        print(_green(_bold(
            f"[OK] check passed — {len(REQUIRED_FILES)} files, "
            f"{len(MODULES)} modules, config clean")))
        return 0
    print(_red(_bold(f"[FAIL] check failed — {total_fails} issue(s)")))
    return 1


# ---------------------------------------------------------------- test
def cmd_test(_args=None):
    """Run every module's __main__ block as a subprocess."""
    print(_bold("=== test ==="))
    fails = 0
    total_ms = 0
    for m in TESTABLE_MODULES:
        start = time.time()
        try:
            res = subprocess.run(
                [sys.executable, f"{m}.py"],
                cwd=HERE,
                capture_output=True,
                timeout=60,
                env={**os.environ,
                     "SDL_VIDEODRIVER": "dummy",
                     "SDL_AUDIODRIVER": "dummy"},
            )
            ms = int((time.time() - start) * 1000)
            total_ms += ms
            if res.returncode == 0:
                _ok(f"{m:12s} {ms:>4d}ms")
            else:
                _fail(f"{m:12s} {ms:>4d}ms  exit={res.returncode}")
                err = res.stderr.decode(errors="replace")[-600:]
                if err.strip():
                    print(_dim(err))
                fails += 1
        except subprocess.TimeoutExpired:
            _fail(f"{m:12s}  timeout (>60s)")
            fails += 1
        except Exception as e:
            _fail(f"{m:12s}  error: {e}")
            fails += 1

    print()
    if fails == 0:
        print(_green(_bold(
            f"[OK] all {len(TESTABLE_MODULES)} self-tests passed "
            f"in {total_ms}ms")))
        return 0
    print(_red(_bold(f"[FAIL] {fails} self-test(s) failed")))
    return 1


# ---------------------------------------------------------------- smoke
def cmd_smoke(_args=None):
    """Boot the game headless, tick 5s of menu + play, verify no exceptions."""
    print(_bold("=== smoke ==="))
    try:
        import pygame
        from config import WIDTH, HEIGHT
        import save as save_mod
        import game as game_mod

        pygame.init()
        surf = pygame.display.set_mode((WIDTH, HEIGHT))
        save = save_mod.load_save()
        g = game_mod.Game(save)

        # menu: 60 frames
        for _ in range(60):
            g.update(1/60)
            g.draw(surf)

        # force a run (skip tutorial)
        save["settings"]["tutorial_seen"] = True
        g.start_run()

        # play: 300 frames = 5s
        for _ in range(300):
            g.update(1/60)
            g.draw(surf)

        _ok(f"booted, played 5s, no exceptions  (score={g.score}, "
            f"level={g.level}, blocks={len(g.blocks)})")
        pygame.quit()
        print(_green(_bold("[OK] smoke passed")))
        return 0
    except Exception as e:
        _fail(f"smoke failed: {e}")
        traceback.print_exc()
        return 1


# ---------------------------------------------------------------- save utils
def cmd_save(args):
    import save as save_mod
    from config import UPGRADES, CHARACTERS, ACHIEVEMENTS

    path = None
    if "--path" in args:
        i = args.index("--path")
        if i + 1 < len(args):
            path = args[i + 1]

    if path:
        try:
            with open(path) as f:
                s = json.load(f)
        except Exception as e:
            _fail(f"could not read {path}: {e}")
            return 1
    else:
        s = save_mod.load_save()

    print(_bold("=== save ==="))
    print(f"  coins          {_yellow(str(s.get('coins', 0)))}")
    print(f"  lifetime_coins {s.get('lifetime_coins', 0)}")
    print(f"  high_score     {_yellow(str(s.get('high_score', 0)))}")
    print(f"  total_runs     {s.get('total_runs', 0)}")
    print(f"  character      {s.get('character', 'default')}  "
          f"({len(s.get('characters_owned', []))} owned)")
    print(f"  achievements   {len(s.get('achievements', []))}/{len(ACHIEVEMENTS)}")
    print(f"  missions       {len(s.get('missions', []))} active")

    print(_cyan("\n  upgrades:"))
    for key in UPGRADES:
        lvl = s.get("upgrades", {}).get(key, 0)
        mx = sum(1 for c in UPGRADES[key]["costs"] if c >= 0)
        bar = "█" * lvl + "░" * (mx - lvl)
        print(f"    {key:15s}  {bar}  {lvl}/{mx}")

    print(_cyan("\n  leaderboard:"))
    for i, e in enumerate(s.get("leaderboard", [])[:10], 1):
        print(f"    {i:2d}. {e.get('score', 0):>8d}   {e.get('date', '')}")

    print(_cyan("\n  active missions:"))
    for m in s.get("missions", []):
        p, t = int(m.get("progress", 0)), int(m.get("target", 1))
        pct = int(100 * min(1.0, p / max(1, t)))
        print(f"    [{pct:3d}%] {m.get('text', '')}  ({p}/{t})")
    print()
    return 0


def cmd_give(args):
    if not args:
        print(_red("usage: python debug.py give N"))
        return 2
    try:
        n = int(args[0])
    except ValueError:
        print(_red(f"not a number: {args[0]!r}"))
        return 2
    import save as save_mod
    s = save_mod.load_save()
    before = s.get("coins", 0)
    save_mod.add_coins(s, n)
    save_mod.write_save(s)
    _ok(f"coins {before} -> {s['coins']}  (+{n})")
    return 0


def cmd_unlock_all(args):
    import save as save_mod
    from config import ACHIEVEMENTS, CHARACTERS
    s = save_mod.load_save()
    for a in ACHIEVEMENTS:
        save_mod.unlock_achievement(s, a["id"])
    owned = set(s.get("characters_owned", []))
    for c in CHARACTERS:
        owned.add(c["id"])
    s["characters_owned"] = sorted(owned)
    save_mod.write_save(s)
    _ok(f"achievements {len(s['achievements'])}/{len(ACHIEVEMENTS)}")
    _ok(f"characters owned {len(s['characters_owned'])}/{len(CHARACTERS)}")
    return 0


def cmd_max_upgrades(args):
    import save as save_mod
    from config import UPGRADES
    s = save_mod.load_save()
    s.setdefault("upgrades", {})
    for key, u in UPGRADES.items():
        mx = sum(1 for c in u["costs"] if c >= 0)
        s["upgrades"][key] = mx
    save_mod.write_save(s)
    _ok(f"all {len(UPGRADES)} upgrades set to max tier")
    return 0


def cmd_reset(args):
    import save as save_mod
    from config import SAVE_FILE
    if not os.path.isfile(SAVE_FILE):
        _warn(f"no save file at {SAVE_FILE}")
        return 0
    ans = input(f"Delete {SAVE_FILE}? This cannot be undone. [y/N] ").strip().lower()
    if ans != "y":
        print(_dim("aborted"))
        return 0
    try:
        os.remove(SAVE_FILE)
        _ok(f"removed {SAVE_FILE}")
    except Exception as e:
        _fail(f"could not remove: {e}")
        return 1
    return 0


def cmd_cheats(args):
    if not args or args[0] not in ("on", "off"):
        print(_red("usage: python debug.py cheats on|off"))
        return 2
    state = args[0] == "on"
    import save as save_mod
    s = save_mod.load_save()
    s.setdefault("settings", {})["debug_cheats"] = state
    save_mod.write_save(s)
    _ok(f"cheats {'enabled' if state else 'disabled'}")

    if state:
        print()
        print(_yellow("To activate cheats in-game, add these 5 lines at the"))
        print(_yellow("top of _update_play() in game.py:"))
        print(_dim("    cheats = self.save.get('settings', {}).get('debug_cheats', False)"))
        print(_dim("    if cheats and self.player:"))
        print(_dim("        self.player.invuln_timer = 0.1"))
        print(_dim("        self.player.heat = HEAT_METER_MAX"))
        print(_dim("        self.player.dash_charges = 99"))
    return 0


def cmd_dump_config(args):
    from config import (
        UPGRADES, MISSION_TEMPLATES, CHARACTERS,
        DIFFICULTY_RAMP_TIME, LEVEL_INTERVAL, MAX_LEVEL,
        SPAWN_INTERVAL_BASE, SPAWN_INTERVAL_MAX,
        FALL_SPEED_BASE, FALL_SPEED_MAX,
        DASH_DISTANCE, DASH_COOLDOWN, ATTRACT_COOLDOWN,
        HEAT_METER_MAX, NEAR_MISS_RADIUS,
    )
    print(_bold("=== config dump ==="))

    print(_cyan("\n[difficulty]"))
    print(f"  time to max      {DIFFICULTY_RAMP_TIME:.1f}s")
    print(f"  level interval   {LEVEL_INTERVAL:.1f}s  (max {MAX_LEVEL})")
    print(f"  spawn interval   {SPAWN_INTERVAL_BASE:.2f}s -> {SPAWN_INTERVAL_MAX:.2f}s")
    print(f"  fall speed       {FALL_SPEED_BASE:.0f} -> {FALL_SPEED_MAX:.0f} px/s")

    print(_cyan("\n[player]"))
    print(f"  dash             {DASH_DISTANCE:.0f}px @ {DASH_COOLDOWN:.1f}s cd")
    print(f"  attract          {ATTRACT_COOLDOWN:.1f}s cd")
    print(f"  near-miss        < {NEAR_MISS_RADIUS:.0f}px")
    print(f"  heat meter       {HEAT_METER_MAX:.0f}")

    print(_cyan("\n[upgrades]"))
    grand_total = 0
    for key, u in UPGRADES.items():
        mx = sum(1 for c in u["costs"] if c >= 0)
        tot = sum(c for c in u["costs"] if c >= 0)
        grand_total += tot
        print(f"  {key:15s}  {mx} tiers  {tot:>5d} coins  "
              f"({u['effects'][0]} -> {u['effects'][-1]})")
    print(f"  {'TOTAL TO MAX':15s}  {grand_total:>5d} coins")

    print(_cyan("\n[missions]"))
    avg = sum(t["reward"] for t in MISSION_TEMPLATES) / len(MISSION_TEMPLATES)
    for t in MISSION_TEMPLATES:
        print(f"  {t['id']:14s}  {t['reward']:>3d}c  targets={t['targets']}")
    print(f"  avg reward       {avg:.1f}c per mission")

    print(_cyan("\n[characters]"))
    for c in CHARACTERS:
        mods = ", ".join(f"{k}+{v}" for k, v in c.get("mods", {}).items()) or "-"
        print(f"  {c['name']:8s}  {c['cost']:>4d}c  {mods}")
    print()
    return 0


# ---------------------------------------------------------------- runner
COMMANDS = {
    "check":        cmd_check,
    "test":         cmd_test,
    "smoke":        cmd_smoke,
    "save":         cmd_save,
    "give":         cmd_give,
    "unlock-all":   cmd_unlock_all,
    "max-upgrades": cmd_max_upgrades,
    "reset":        cmd_reset,
    "cheats":       cmd_cheats,
    "dump-config":  cmd_dump_config,
}


def cmd_all(args):
    start = time.time()
    rc1 = cmd_check();  print()
    rc2 = cmd_test();   print()
    rc3 = cmd_smoke();  print()
    elapsed = int((time.time() - start) * 1000)

    print(_bold("=== summary ==="))
    for name, rc in (("check", rc1), ("test", rc2), ("smoke", rc3)):
        mark = _green("[OK]") if rc == 0 else _red("[FAIL]")
        print(f"  {mark} {name}")
    print(f"\n  total {elapsed}ms")
    return max(rc1, rc2, rc3)


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help", "help"):
        print(__doc__)
        return 0

    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == "all":
        return cmd_all(rest)
    if cmd not in COMMANDS:
        print(_red(f"unknown command: {cmd}"))
        print(__doc__)
        return 2

    try:
        return COMMANDS[cmd](rest)
    except KeyboardInterrupt:
        print(_dim("\ninterrupted"))
        return 130
    except Exception as e:
        print(_red(f"error: {e}"))
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())