"""
config.py — every tunable constant, upgrade definition, and mission template.

This is the SINGLE SOURCE OF TRUTH for game balance. Nothing else should
hard-code numbers that a designer might want to tweak.

Import as:
    from config import *
    # or selectively:
    from config import UPGRADES, MISSION_TEMPLATES, PLAYER_SPEED
"""

import pygame
import os
SAVE_FILE = os.path.join(os.path.expanduser("~"), ".neon_dodge_save.json")

# ============================================================ WINDOW
WIDTH, HEIGHT = 800, 600
FPS = 60
TITLE = "NEON DODGE 2.2"

# ============================================================ COLORS
COLOR_BG        = (7, 8, 14)
COLOR_GRID      = (16, 18, 30)
COLOR_TEXT      = (230, 240, 255)
COLOR_TEXT_DIM  = (90, 100, 130)
COLOR_TEXT_MUTED= (140, 150, 180)
COLOR_ACCENT    = (0, 255, 200)     # brand / player
COLOR_WARN      = (255, 90, 130)    # danger / death
COLOR_GOLD      = (255, 215, 0)     # coins / rewards
COLOR_LASER     = (255, 60, 110)
COLOR_PURPLE    = (170, 90, 255)    # slow-mo
COLOR_PINK      = (255, 90, 180)    # mult
COLOR_GREEN     = (0, 255, 200)
COLOR_WHITE     = (255, 255, 255)

PLAYER_COLOR = COLOR_ACCENT         # kept for backwards-compat with visuals

# Block palette — random pick per spawn
NEON_PALETTE = [
    (0, 255, 200),
    (0, 190, 255),
    (170, 90, 255),
    (255, 90, 180),
    (255, 215, 0),
]

STAR_COLORS = [
    (90, 110, 170),
    (130, 100, 190),
    (100, 160, 190),
    (140, 130, 200),
]

# ============================================================ GRID / PARALLAX
GRID_SIZE = 50
GRID_SCROLL_SPEED = 40.0            # px/sec baseline
STAR_COUNT = 90
STAR_SPEED_MIN = 25.0
STAR_SPEED_MAX = 90.0

# ============================================================ PLAYER (base — before upgrades)
PLAYER_RADIUS = 11
PLAYER_BASE_SPEED = 540.0           # keys mode
PLAYER_MOUSE_LERP = 20.0            # exponential smoothing factor
PLAYER_BOUNDS_PAD = 14              # clamp margin from screen edge
TRAIL_LENGTH = 14

# ============================================================ DASH (left click)
DASH_DISTANCE       = 130.0         # px of instant translation
DASH_DURATION       = 0.10          # seconds the movement is applied over
DASH_COOLDOWN       = 1.5           # base seconds between dashes
DASH_INVULN         = 0.25          # i-frames granted during dash
DASH_MAX_CHARGES    = 1             # upgradeable to 2, 3
DASH_COIN_DROP      = 3             # coins dropped per dash (from blocks killed)

# ============================================================ ATTRACT (right click)
ATTRACT_RADIUS      = 180.0         # initial magnet pull radius
ATTRACT_DURATION    = 0.4           # how long the pull is active
ATTRACT_COOLDOWN    = 5.0
ATTRACT_PULL_SPEED  = 900.0         # px/sec of attraction

# ============================================================ OVERCHARGE (hold LMB @ max combo)
OVERCHARGE_RADIUS   = 240.0
OVERCHARGE_DAMAGE_RADIUS = 200.0    # blocks within this die
OVERCHARGE_COIN_PER_BLOCK = 2
OVERCHARGE_FREEZE   = 0.5           # brief screen freeze (cinematic beat)

# ============================================================ COMBO / HEAT
NEAR_MISS_RADIUS    = 32.0          # distance threshold for near-miss
COMBO_WINDOW        = 1.6           # seconds to chain a combo
COMBO_BASE_POINTS   = 5             # multiplied by current combo stack
COMBO_MAX_STACKS    = 20            # combo meter caps here
HEAT_METER_MAX      = 100           # internal heat, hits max = overcharge ready

# ============================================================ DIFFICULTY
DIFFICULTY_RAMP_TIME    = 50.0      # seconds to reach max difficulty
LEVEL_INTERVAL          = 15.0      # seconds between levels
MAX_LEVEL               = 5

# Block spawning (linear interpolation between base and max by difficulty)
SPAWN_INTERVAL_BASE     = 0.62
SPAWN_INTERVAL_MAX      = 0.20
SPAWN_INTERVAL_JITTER   = 0.20      # ± this fraction of the interval

FALL_SPEED_BASE         = 190.0
FALL_SPEED_MAX          = 740.0

BLOCK_MIN_W             = 50
BLOCK_MAX_W             = 150
BLOCK_MIN_H             = 22
BLOCK_MAX_H             = 46

# Sweeper blocks (horizontal drift)
SWEEPER_CHANCE_BASE     = 0.0       # before difficulty 0.35
SWEEPER_CHANCE_MAX      = 0.30
SWEEPER_SPEED_MIN       = 60.0
SWEEPER_SPEED_MAX       = 130.0

# Lasers
LASER_UNLOCK_LEVEL      = 3
LASER_WARN_TIME         = 1.4       # telegraph duration
LASER_FIRE_TIME         = 0.28      # beam active duration
LASER_INTERVAL_MIN      = 4.5
LASER_INTERVAL_MAX      = 7.0
LASER_Y_MIN             = 90
LASER_Y_MAX             = 450       # HEIGHT * 0.75

# ============================================================ POWER-UPS
POWERUP_INTERVAL_MIN    = 6.5
POWERUP_INTERVAL_MAX    = 10.0
POWERUP_FALL_SPEED      = 130.0
POWERUP_RADIUS          = 14        # pickup collision radius
POWERUP_DRAW_SIZE       = 28

# Durations and values (before upgrades)
SLOWMO_DURATION         = 4.0
SLOWMO_WORLD_SCALE      = 0.35      # world dt multiplier
SLOWMO_PLAYER_SCALE     = 0.55      # player dt multiplier (feels fair)

MULT_DURATION           = 6.0
MULT_FACTOR             = 2         # 2x score

GEM_VALUE               = 75
SHIELD_IFRAMES          = 1.2       # seconds after shield breaks
SHIELD_STARTING_COUNT   = 0         # upgradeable

# Spawn weights — gem appears often, shield rare
POWERUP_WEIGHTS = {
    'gem':    40,
    'shield': 15,
    'slow':   20,
    'mult':   25,
}

# ============================================================ COINS
COIN_RADIUS         = 6
COIN_FALL_SPEED     = 150.0         # coins dropped by dash fall this fast
COIN_ATTRACT_RADIUS = 80.0          # auto-pickup radius
COIN_BASE_VALUE     = 1             # multiplied by upgrades + mult
COIN_LIFETIME       = 6.0           # seconds before fade-out
COIN_SPAWN_FROM_BLOCK_CHANCE = 0.9  # fraction of dead blocks that drop coins

# ============================================================ SCORING
SCORE_PER_SECOND    = 10
NEAR_MISS_COIN_BONUS= 1             # extra coin per near-miss (base)

# ============================================================ SCREEN EFFECTS
SHAKE_ON_DEATH      = 26.0
SHAKE_ON_SHIELD     = 16.0
SHAKE_ON_NEAR_MISS  = 5.0           # minimum
SHAKE_ON_COMBO      = 6.0           # added on top
SHAKE_DECAY         = 70.0          # px/sec²
FLASH_ON_DEATH      = 1.0
FLASH_DECAY         = 3.5           # 1/sec

# ============================================================ UPGRADES
# Each upgrade has 4 purchasable tiers. `effects` has 5 entries (index 0 = base).
# `costs` has 4 entries (cost to go from tier i to i+1).
UPGRADES = {
    "move_speed": {
        "label": "Move Speed",
        "desc": "Move faster with mouse/keys",
        "costs": [50, 150, 400, 1000],
        "effects": [0, 30, 70, 120, 180],   # + px/sec
        "icon": "»",
    },
    "dash_cd": {
        "label": "Dash Cooldown",
        "desc": "Reduces dash cooldown",
        "costs": [80, 220, 550, 1200],
        "effects": [0, 0.2, 0.45, 0.75, 1.0],  # - seconds
        "icon": "⟳",
    },
    "dash_charges": {
        "label": "Dash Charges",
        "desc": "Hold more dash charges",
        "costs": [200, 800, 2000, -1],
        "effects": [1, 2, 3, 4, 4],
        "icon": "⚡",
    },
    "magnet": {
        "label": "Magnet Radius",
        "desc": "Coins auto-attract from further",
        "costs": [60, 180, 500, 1100],
        "effects": [80, 120, 170, 230, 300],
        "icon": "◉",
    },
    "coin_value": {
        "label": "Coin Value",
        "desc": "Every coin is worth more",
        "costs": [100, 300, 700, 1500],
        "effects": [1, 2, 3, 4, 5],
        "icon": "◆",
    },
    "start_shield": {
        "label": "Starting Shield",
        "desc": "Begin each run with a shield",
        "costs": [400, 1200, -1, -1],
        "effects": [0, 1, 2, 2, 2],
        "icon": "⬡",
    },
    "combo_window": {
        "label": "Combo Window",
        "desc": "Longer window to chain combos",
        "costs": [120, 350, 800, -1],
        "effects": [1.6, 1.9, 2.2, 2.5, 2.5],  # seconds
        "icon": "∞",
    },
}

# ============================================================ MISSIONS
# Each template has an id, human-readable text with {n} placeholder, a pool of
# possible targets, and a coin reward. On completion, the player is credited
# and a new mission fills the slot.
MISSION_TEMPLATES = [
    {"id": "score",       "text": "Score {n} points",                 "targets": [1000, 2500, 5000, 10000],  "reward": 75,  "metric": "score"},
    {"id": "coins",       "text": "Collect {n} coins in one run",     "targets": [30, 60, 100, 200],         "reward": 100, "metric": "run_coins"},
    {"id": "near",        "text": "Chain {n} near-misses",            "targets": [10, 25, 50, 100],          "reward": 80,  "metric": "run_near_misses"},
    {"id": "dash",        "text": "Dash {n} times in one run",        "targets": [10, 20, 40, 80],           "reward": 60,  "metric": "run_dashes"},
    {"id": "survive",     "text": "Survive {n} seconds",              "targets": [30, 60, 90, 120],          "reward": 90,  "metric": "run_time"},
    {"id": "overcharge",  "text": "Trigger {n} Overcharges",          "targets": [1, 3, 5, 8],               "reward": 150, "metric": "run_overcharges"},
    {"id": "gems",        "text": "Collect {n} gems",                 "targets": [3, 8, 15, 25],             "reward": 120, "metric": "run_gems"},
    {"id": "total_coins", "text": "Collect {n} coins (lifetime)",     "targets": [500, 2000, 5000, 10000],   "reward": 200, "metric": "total_coins"},
    {"id": "total_runs",  "text": "Play {n} runs",                    "targets": [10, 25, 50, 100],          "reward": 50,  "metric": "total_runs"},
    {"id": "no_dash",     "text": "Score {n} without dashing",        "targets": [500, 1500, 3000, 6000],    "reward": 180, "metric": "score_no_dash"},
]

MISSION_SLOTS = 3                   # number of active missions on-screen

# ============================================================ ACHIEVEMENTS
# Unlock-once, credited the moment the condition is hit. Awards coins.
ACHIEVEMENTS = [
    {"id": "first_blood",   "text": "First Near-Miss",       "reward": 10},
    {"id": "first_dash",    "text": "First Dash",            "reward": 10},
    {"id": "first_attract", "text": "First Attract",         "reward": 10},
    {"id": "first_over",    "text": "First Overcharge",      "reward": 50},
    {"id": "combo_10",      "text": "10x Combo",             "reward": 25},
    {"id": "combo_25",      "text": "25x Combo",             "reward": 75},
    {"id": "combo_50",      "text": "50x Combo",             "reward": 200},
    {"id": "score_5k",      "text": "Score 5,000",           "reward": 50},
    {"id": "score_10k",     "text": "Score 10,000",          "reward": 100},
    {"id": "score_25k",     "text": "Score 25,000",          "reward": 250},
    {"id": "survive_60",    "text": "Survive 60s",           "reward": 50},
    {"id": "survive_120",   "text": "Survive 120s",          "reward": 150},
    {"id": "coins_100",     "text": "100 Coins Lifetime",    "reward": 25},
    {"id": "coins_1000",    "text": "1,000 Coins Lifetime",  "reward": 100},
    {"id": "runs_10",       "text": "Play 10 Runs",          "reward": 25},
    {"id": "runs_50",       "text": "Play 50 Runs",          "reward": 100},
    {"id": "upgrade_1",     "text": "First Upgrade",         "reward": 25},
    {"id": "upgrade_all",   "text": "Max Any Upgrade",       "reward": 300},
    {"id": "all_powerups",  "text": "All Power-ups In One Run","reward": 100},
    {"id": "perfect_10s",   "text": "10s Without Near-Miss", "reward": 40},
]

# ============================================================ CHARACTERS
# Cosmetic + small stat modifiers. Index 0 = free starter.
CHARACTERS = [
    {"id": "default", "name": "Nova",   "cost": 0,    "color": (0, 255, 200),
     "mods": {}},
    {"id": "ember",   "name": "Ember",  "cost": 500,  "color": (255, 120, 60),
     "mods": {"combo_window": 0.3}},            # easier combos
    {"id": "frost",   "name": "Frost",  "cost": 800,  "color": (120, 200, 255),
     "mods": {"slowmo_duration": 1.0}},         # longer slow-mo
    {"id": "gold",    "name": "Midas",  "cost": 1500, "color": (255, 215, 0),
     "mods": {"coin_value": 1}},                # +1 coin per pickup
]

# ============================================================ DEFAULT SAVE SHAPE
# If save.json is missing or corrupt, this is what gets created.
DEFAULT_SAVE = {
    "version": 1,
    "coins": 0,
    "lifetime_coins": 0,
    "total_runs": 0,
    "high_score": 0,
    "upgrades": {k: 0 for k in UPGRADES.keys()},
    "character": "default",
    "characters_owned": ["default"],
    "achievements": [],
    "missions": [],             # list of {template_id, target, progress, reward}
    "leaderboard": [],          # [{score, date}], top 10
    "settings": {
        "master_volume": 0.8,
        "music_volume": 0.55,
        "sfx_volume": 0.9,
        "fullscreen": False,
        "tutorial_seen": False,
    },
}

# ============================================================ FILE PATHS
import os as _os
import sys as _sys
from pathlib import Path as _Path


def _user_data_dir():
    r"""Return a writable per-user directory, OS-appropriate.

    Linux:   $XDG_DATA_HOME/NeonDodge   (~/.local/share/NeonDodge)
    macOS:   ~/Library/Application Support/NeonDodge
    Windows: %APPDATA%\NeonDodge
    """
    if _sys.platform == "win32":
        base = _os.environ.get("APPDATA") or _os.path.expanduser("~")
    elif _sys.platform == "darwin":
        base = _os.path.expanduser("~/Library/Application Support")
    else:
        base = _os.environ.get("XDG_DATA_HOME") or \
               _os.path.expanduser("~/.local/share")
    d = _Path(base) / "NeonDodge"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        d = _Path(_os.path.expanduser("~"))
    return d


_SAVE_DIR = _user_data_dir()
SAVE_FILE = str(_SAVE_DIR / "neon_dodge_save.json")
# Legacy names — loaded once and migrated
LEGACY_HS_FILE = "neon_dodge_highscore.json"
LEGACY_SAVE_FILE = "neon_dodge_save.json"   # old CWD-relative path

# ============================================================ KEY BINDINGS
# Stored as pygame constants for the default setup; the settings screen can
# rewrite these in-save later. Keep all keys here so nothing is hard-coded.
KEYS = {
    "pause":      pygame.K_p,
    "mute":       pygame.K_m,
    "fullscreen": pygame.K_F11,
    "fullscreen_alt": pygame.K_f,
    "quit":       pygame.K_ESCAPE,
    "start":      (pygame.K_SPACE, pygame.K_RETURN),
    "up":         (pygame.K_UP,    pygame.K_w),
    "down":       (pygame.K_DOWN,  pygame.K_s),
    "left":       (pygame.K_LEFT,  pygame.K_a),
    "right":      (pygame.K_RIGHT, pygame.K_d),
    "restart":    pygame.K_r,
}

# Mouse buttons
MOUSE_DASH  = 1                     # left click
MOUSE_ATTRACT = 3                   # right click

# ============================================================ AUDIO
AUDIO_SAMPLE_RATE = 44100
AUDIO_CHANNELS    = 2
AUDIO_BUFFER      = 512
AUDIO_RESERVED    = 1               # ch0 reserved for music

# ============================================================ MISC
TEXT_POPUP_LIFE = 0.9               # seconds floating text lives
PARTICLE_GRAVITY = 320.0
PARTICLE_DRAG    = 2.2
LOADING_MIN_MS   = 100              # show loading screen for at least this