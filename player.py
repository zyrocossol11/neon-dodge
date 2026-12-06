"""
player.py — the player character and its three active abilities.

Active abilities
----------------
    Dash      LMB, requires >=1 charge. Instant 130px burst toward cursor
              with i-frames, then a short grace period. Charges recharge
              over time (upgradeable). Dash kills are handled by game.py.

    Attract   RMB, 5s cooldown. Magnetically pulls coins and power-ups
              within ATTRACT_RADIUS for ATTRACT_DURATION. Passive magnet
              (from upgrade) always runs at reduced radius.

    Overcharge LMB when the heat meter is full. Consumes all heat, returns
              a dict the game uses to spawn a shockwave + kill nearby blocks.

Heat
----
    0..100. Filled by near-misses via player.add_heat(). When it caps, the
    player glows gold and any LMB fires an overcharge instead of a dash.
    Not tied to combo timeout — the game resets heat separately if desired.

Public API
----------
    Player(x, y, upgrades=dict, character=dict)
    player.reset()                             — back to fresh run state
    player.update(dt, mouse_pos, keys)         — movement, timers, trail
    player.try_dash(target_x, target_y)        -> bool
    player.try_attract()                       -> bool
    player.try_overcharge()                    -> dict | None
    player.add_heat(amount)
    player.add_shield()
    player.take_hit()                          -> bool (True = died)
    player.is_invulnerable()                   -> bool

    Properties:
    player.dash_ready        bool
    player.overcharge_ready  bool
    player.magnet_radius     float
    player.has_shield        bool
    player.character_mods    dict (game reads for its own effects)
"""

import math
import pygame

from config import (
    WIDTH, HEIGHT,
    PLAYER_COLOR, COLOR_GOLD, COLOR_GREEN, COLOR_PURPLE,
    PLAYER_BASE_SPEED, PLAYER_MOUSE_LERP, PLAYER_BOUNDS_PAD, TRAIL_LENGTH,
    DASH_DISTANCE, DASH_DURATION, DASH_INVULN,
    ATTRACT_RADIUS, ATTRACT_DURATION, ATTRACT_COOLDOWN,
    OVERCHARGE_RADIUS, OVERCHARGE_DAMAGE_RADIUS,
    HEAT_METER_MAX, SHIELD_IFRAMES,
    UPGRADES,
)
from visuals import get_glow


class Player:
    # ----------------------------------------------------------------- ctor
    def __init__(self, x, y, upgrades=None, character=None):
        self.upgrades = upgrades or {}
        self.character = character or {}
        self.character_mods = dict(self.character.get("mods", {}))

        # Derived stats (cached once, applied every run via reset)
        self.speed_bonus       = self._upgrade("move_speed", 0)
        self.dash_cd_bonus     = self._upgrade("dash_cd", 0)
        self.max_dash_charges  = max(1, int(self._upgrade("dash_charges", 1)))
        self.base_magnet       = self._upgrade("magnet", 80)
        self.starting_shields  = int(self._upgrade("start_shield", 0))

        # Custom character mods add to base
        self.base_magnet += float(self.character_mods.get("magnet", 0))

        # Position
        self.x = float(x)
        self.y = float(y)

        # Runtime state (populated by reset)
        self.reset()

    def _upgrade(self, key, default):
        """Read the current effect of an upgrade at its purchased level."""
        level = int(self.upgrades.get(key, 0))
        effects = UPGRADES.get(key, {}).get("effects")
        if not effects:
            return default
        return effects[min(level, len(effects) - 1)]

    # ----------------------------------------------------------------- lifecycle
    def reset(self):
        """Reset all per-run state. Upgrades and character mods survive."""
        self.trail = []
        self.dash_charges = int(self.max_dash_charges)
        self.dash_cooldown = 0.0
        self.dash_timer = 0.0
        self.dash_from = (self.x, self.y)
        self.dash_to   = (self.x, self.y)
        self.dash_invuln = 0.0
        self.dash_pulse = 0.0
        self.attract_timer = 0.0
        self.attract_cooldown = 0.0
        self.attract_pulse = 0.0
        self.heat = 0.0
        self.shield_count = int(self.starting_shields)
        self.invuln_timer = 0.0
        self.overcharge_flash = 0.0
        self.use_mouse = True
        self.last_mouse = None

    # ----------------------------------------------------------------- queries
    @property
    def dash_ready(self):
        return self.dash_charges > 0 and self.dash_timer <= 0.0

    @property
    def overcharge_ready(self):
        return self.heat >= HEAT_METER_MAX

    @property
    def has_shield(self):
        return self.shield_count > 0

    @property
    def magnet_radius(self):
        """Current pickup radius for coins/power-ups. Attract supersedes passive."""
        if self.attract_timer > 0.0:
            return max(self.base_magnet, ATTRACT_RADIUS)
        return self.base_magnet

    def is_invulnerable(self):
        return self.dash_invuln > 0.0 or self.invuln_timer > 0.0

    def dash_cd_effective(self):
        """Seconds between dash charges after upgrade bonus is applied."""
        from config import DASH_COOLDOWN
        return max(0.4, DASH_COOLDOWN - self.dash_cd_bonus)

    # ----------------------------------------------------------------- update
    def update(self, dt, mouse_pos, keys=None):
        # ---- timers
        if self.dash_invuln    > 0: self.dash_invuln    = max(0.0, self.dash_invuln    - dt)
        if self.invuln_timer   > 0: self.invuln_timer   = max(0.0, self.invuln_timer   - dt)
        if self.attract_timer  > 0: self.attract_timer  = max(0.0, self.attract_timer  - dt)
        if self.attract_cooldown > 0: self.attract_cooldown = max(0.0, self.attract_cooldown - dt)
        if self.overcharge_flash > 0: self.overcharge_flash = max(0.0, self.overcharge_flash - dt)
        if self.dash_pulse     > 0: self.dash_pulse     = max(0.0, self.dash_pulse     - dt)
        if self.attract_pulse  > 0: self.attract_pulse  = max(0.0, self.attract_pulse  - dt)

        self._update_dash_charges(dt)

        # ---- movement
        if self.dash_timer > 0.0:
            self._interp_dash(dt)
        else:
            self._move(dt, mouse_pos, keys)

        # ---- clamp to bounds
        self.x = max(PLAYER_BOUNDS_PAD, min(WIDTH  - PLAYER_BOUNDS_PAD, self.x))
        self.y = max(PLAYER_BOUNDS_PAD, min(HEIGHT - PLAYER_BOUNDS_PAD, self.y))

        # ---- trail (sparser when keying so it doesn't stretch weirdly)
        self.trail.append((self.x, self.y))
        if len(self.trail) > TRAIL_LENGTH:
            self.trail.pop(0)

    def _move(self, dt, mouse_pos, keys):
        # Keyboard overrides mouse
        if keys is not None:
            kx = (keys[pygame.K_RIGHT] or keys[pygame.K_d]) - \
                 (keys[pygame.K_LEFT]  or keys[pygame.K_a])
            ky = (keys[pygame.K_DOWN]  or keys[pygame.K_s]) - \
                 (keys[pygame.K_UP]    or keys[pygame.K_w])
            if kx or ky:
                self.use_mouse = False
                speed = PLAYER_BASE_SPEED + self.speed_bonus
                self.x += kx * speed * dt
                self.y += ky * speed * dt
                return

        # Mouse tracking with a small deadzone so a stray pixel doesn't
        # yank control away from a keyboard player.
        if mouse_pos is not None:
            mx, my = mouse_pos
            if self.last_mouse is None:
                self.last_mouse = (mx, my)
                self.use_mouse = True
            else:
                dmx = mx - self.last_mouse[0]
                dmy = my - self.last_mouse[1]
                if dmx * dmx + dmy * dmy > 25:  # 5px threshold
                    self.last_mouse = (mx, my)
                    self.use_mouse = True
            if self.use_mouse:
                # Speed upgrade scales mouse-follow responsiveness too
                speed_scale = 1.0 + self.speed_bonus / PLAYER_BASE_SPEED
                t = 1.0 - math.exp(-PLAYER_MOUSE_LERP * speed_scale * dt)
                self.x += (mx - self.x) * t
                self.y += (my - self.y) * t

    def _interp_dash(self, dt):
        """Lerp from dash_from to dash_to over DASH_DURATION seconds."""
        self.dash_timer = max(0.0, self.dash_timer - dt)
        t = 1.0 - (self.dash_timer / DASH_DURATION)
        t = max(0.0, min(1.0, t))
        self.x = self.dash_from[0] + (self.dash_to[0] - self.dash_from[0]) * t
        self.y = self.dash_from[1] + (self.dash_to[1] - self.dash_from[1]) * t

    def _update_dash_charges(self, dt):
        if self.dash_charges >= self.max_dash_charges:
            self.dash_cooldown = 0.0
            return
        self.dash_cooldown -= dt
        if self.dash_cooldown <= 0.0:
            self.dash_charges += 1
            if self.dash_charges < self.max_dash_charges:
                self.dash_cooldown = self.dash_cd_effective()
            else:
                self.dash_cooldown = 0.0

    # ----------------------------------------------------------------- actions
    def try_dash(self, target_x, target_y):
        """Dash toward (target_x, target_y). Returns True on success."""
        if self.dash_charges <= 0 or self.dash_timer > 0.0:
            return False
        dx = target_x - self.x
        dy = target_y - self.y
        dist = math.hypot(dx, dy)
        if dist < 1.0:
            return False
        # Clamp vector length to DASH_DISTANCE
        if dist > DASH_DISTANCE:
            scale = DASH_DISTANCE / dist
            dx *= scale
            dy *= scale

        self.dash_from = (self.x, self.y)
        tx = self.x + dx
        ty = self.y + dy
        # Clamp destination to bounds so the interpolation never lands off-screen
        tx = max(PLAYER_BOUNDS_PAD, min(WIDTH  - PLAYER_BOUNDS_PAD, tx))
        ty = max(PLAYER_BOUNDS_PAD, min(HEIGHT - PLAYER_BOUNDS_PAD, ty))
        self.dash_to = (tx, ty)

        self.dash_timer = DASH_DURATION
        self.dash_invuln = max(self.dash_invuln, DASH_INVULN)
        self.dash_charges -= 1
        if self.dash_cooldown <= 0.0 and self.dash_charges < self.max_dash_charges:
            self.dash_cooldown = self.dash_cd_effective()
        self.dash_pulse = 0.2
        return True

    def try_attract(self):
        if self.attract_cooldown > 0.0 or self.attract_timer > 0.0:
            return False
        self.attract_timer = ATTRACT_DURATION
        self.attract_cooldown = ATTRACT_COOLDOWN
        self.attract_pulse = 0.3
        return True

    def try_overcharge(self):
        """Returns a damage spec dict on success, None otherwise."""
        if not self.overcharge_ready:
            return None
        self.heat = 0.0
        self.overcharge_flash = 0.5
        return {
            "x": self.x,
            "y": self.y,
            "radius": OVERCHARGE_RADIUS,
            "damage_radius": OVERCHARGE_DAMAGE_RADIUS,
        }

    # ----------------------------------------------------------------- pickups
    def add_heat(self, amount):
        self.heat = min(HEAT_METER_MAX, self.heat + float(amount))

    def add_shield(self):
        self.shield_count += 1

    def take_hit(self):
        """Resolve a hit. Returns True if the player dies, False otherwise."""
        if self.is_invulnerable():
            return False
        if self.shield_count > 0:
            self.shield_count -= 1
            self.invuln_timer = SHIELD_IFRAMES
            return False
        return True

    # ----------------------------------------------------------------- draw
    def draw(self, surf, ox=0, oy=0):
        # Trail
        n = max(1, len(self.trail))
        for i, (tx, ty) in enumerate(self.trail):
            f = (i + 1) / n
            rr = max(1, int(2 + 7 * f))
            c = (int(PLAYER_COLOR[0] * f * f * 0.85),
                 int(PLAYER_COLOR[1] * f * f * 0.85),
                 int(PLAYER_COLOR[2] * f * f * 0.85))
            pygame.draw.circle(surf, c, (int(tx) + ox, int(ty) + oy), rr)

        now = pygame.time.get_ticks()
        px = int(self.x) + ox
        py = int(self.y) + oy

        # Attract aura (purple ring while active)
        if self.attract_timer > 0.0:
            pulse = 0.5 + 0.5 * math.sin(now * 0.02)
            rr = int(ATTRACT_RADIUS * (0.35 + 0.15 * pulse))
            a = 40 + int(50 * pulse)
            s = pygame.Surface((rr * 2 + 8, rr * 2 + 8), pygame.SRCALPHA)
            pygame.draw.circle(s, (*COLOR_PURPLE, a), (rr + 4, rr + 4), rr, 2)
            surf.blit(s, (px - rr - 4, py - rr - 4))

        # Core (flicker while invuln)
        show_core = self.invuln_timer <= 0.0 or int(self.invuln_timer * 20) % 2 == 0
        if show_core:
            g = get_glow(46, PLAYER_COLOR)
            surf.blit(g, (px - 46, py - 46), special_flags=pygame.BLEND_RGB_ADD)
            pygame.draw.circle(surf, (235, 255, 250), (px, py), 9)

        # Heat indicator (arc around player, or gold aura when ready)
        if self.heat > 0.0:
            ratio = self.heat / HEAT_METER_MAX
            if ratio >= 1.0:
                pulse = 0.5 + 0.5 * math.sin(now * 0.01)
                rr = int(20 + 5 * pulse)
                a = 200 + int(55 * pulse)
                s = pygame.Surface((rr * 2 + 8, rr * 2 + 8), pygame.SRCALPHA)
                pygame.draw.circle(s, (*COLOR_GOLD, a), (rr + 4, rr + 4), rr, 3)
                surf.blit(s, (px - rr - 4, py - rr - 4))
            else:
                rr = 18
                arc = pygame.Surface((rr * 2 + 8, rr * 2 + 8), pygame.SRCALPHA)
                rect = pygame.Rect(4, 4, rr * 2, rr * 2)
                pygame.draw.arc(arc, (*COLOR_GOLD, 200),
                                rect, math.pi / 2, math.pi / 2 + ratio * math.tau, 3)
                surf.blit(arc, (px - rr - 4, py - rr - 4))

        # Shield rings (stacked)
        for i in range(self.shield_count):
            pulse = 0.5 + 0.5 * math.sin(now * 0.008 + i * 0.8)
            rr = int(22 + 3 * pulse + i * 4)
            a = 100 + int(120 * pulse)
            s = pygame.Surface((rr * 2 + 8, rr * 2 + 8), pygame.SRCALPHA)
            pygame.draw.circle(s, (*COLOR_GREEN, a), (rr + 4, rr + 4), rr, 2)
            surf.blit(s, (px - rr - 4, py - rr - 4))

        # Overcharge flash (short expanding gold ring)
        if self.overcharge_flash > 0.0:
            t = self.overcharge_flash / 0.5
            rr = int(OVERCHARGE_RADIUS * (1.0 - t * 0.5))
            a = int(180 * t)
            if rr > 0:
                s = pygame.Surface((rr * 2 + 8, rr * 2 + 8), pygame.SRCALPHA)
                pygame.draw.circle(s, (*COLOR_GOLD, a), (rr + 4, rr + 4), rr, 4)
                surf.blit(s, (px - rr - 4, py - rr - 4))


# ============================================================ self-test
if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))

    from config import (
        DASH_DURATION, DASH_COOLDOWN,
        ATTRACT_DURATION, ATTRACT_COOLDOWN,
        HEAT_METER_MAX, SHIELD_IFRAMES,
        DASH_INVULN,
    )

    print("Testing player.py ...")

    # ---------- movement + basic state
    p = Player(WIDTH / 2, HEIGHT / 2)
    assert p.dash_ready, "starts with a dash ready"
    assert p.dash_charges == 1, "base dash_charges should be 1"
    assert not p.overcharge_ready
    assert not p.has_shield

    p.update(0.016, (p.x + 200, p.y))
    assert p.x > WIDTH / 2, "mouse tracking should pull player toward cursor"

    # ---------- dash mechanics
    p = Player(400, 300)
    before = (p.x, p.y)
    ok = p.try_dash(700, 300)
    assert ok, "dash should succeed with a charge available"
    assert p.dash_charges == 0, "dash should consume a charge"
    assert p.dash_cooldown > 0, "should start recharging after using last charge"
    assert p.is_invulnerable(), "dash should grant i-frames"

    # advance through dash interpolation
    p.update(DASH_DURATION + 0.01, None)
    assert p.x > before[0] + 50, f"dash should move player right (x={p.x})"
    assert not p.dash_ready, "still no charge until recharge completes"

    # recharge
    p.update(DASH_COOLDOWN + 0.05, None)
    assert p.dash_charges >= 1, "dash charge should have refilled"

    # i-frames expire
    p.dash_invuln = 0.0
    p.invuln_timer = 0.0
    assert not p.is_invulnerable()

    # ---------- dash refuses while already dashing
    p = Player(400, 300)
    assert p.try_dash(500, 300)
    assert not p.try_dash(600, 300), "should refuse a second dash mid-dash"

    # ---------- attract
    p = Player(400, 300)
    assert p.try_attract(), "attract should fire when off cooldown"
    assert p.attract_timer > 0
    assert p.attract_cooldown > 0
    assert p.magnet_radius == ATTRACT_RADIUS, "attract radius should override passive"
    assert not p.try_attract(), "should refuse while on cooldown"
    p.update(ATTRACT_DURATION + 0.05, None)
    assert p.attract_timer == 0

    # ---------- heat / overcharge
    p = Player(400, 300)
    p.add_heat(HEAT_METER_MAX / 2)
    assert 0 < p.heat < HEAT_METER_MAX
    assert not p.overcharge_ready
    p.add_heat(HEAT_METER_MAX)  # caps at max
    assert p.heat == HEAT_METER_MAX
    assert p.overcharge_ready

    spec = p.try_overcharge()
    assert spec is not None, "should fire when heat is full"
    assert spec["x"] == p.x and spec["y"] == p.y
    assert spec["radius"] > 0 and spec["damage_radius"] > 0
    assert p.heat == 0.0, "overcharge consumes heat"
    assert not p.overcharge_ready

    # ---------- shields and hit resolution
    p = Player(400, 300)
    assert p.take_hit(), "no shield = dies"
    p.reset()
    p.add_shield(); p.add_shield()
    assert p.shield_count == 2
    assert not p.take_hit(), "first hit absorbed by shield"
    assert p.shield_count == 1
    assert p.is_invulnerable(), "shield break grants i-frames"
    # still invulnerable, so should not die
    assert not p.take_hit()
    # burn the i-frames and hit again
    p.invuln_timer = 0.0
    assert not p.take_hit(), "second shield absorbs"
    assert p.shield_count == 0
    p.invuln_timer = 0.0
    assert p.take_hit(), "no shields, no i-frames = die"

    # ---------- dash i-frames prevent death
    p = Player(400, 300)
    p.try_dash(500, 300)
    assert not p.take_hit(), "dash i-frames should absorb the hit"

    # ---------- starting shield upgrade
    p = Player(400, 300, upgrades={"start_shield": 2})
    assert p.starting_shields == 2
    assert p.shield_count == 2

    # ---------- dash charges upgrade
    p = Player(400, 300, upgrades={"dash_charges": 3})
    assert p.max_dash_charges == 4, "tier 3 -> 4 max charges"
    assert p.dash_charges == 4

    # ---------- magnet upgrade
    p = Player(400, 300, upgrades={"magnet": 3})
    assert p.magnet_radius > 200, "magnet upgrade should widen passive radius"

    # ---------- speed upgrade reduces time-to-target
    p_slow = Player(400, 300)
    p_fast = Player(400, 300, upgrades={"move_speed": 4})
    for _ in range(8):
        p_slow.update(0.016, (700, 300))
        p_fast.update(0.016, (700, 300))
    assert p_fast.x > p_slow.x, "speed upgrade should move faster toward cursor"

    # ---------- draw everything
    p = Player(400, 300, upgrades={"start_shield": 1})
    p.add_heat(HEAT_METER_MAX)
    p.try_dash(500, 300)
    p.try_attract()
    p.draw(screen)
    p.draw(screen, 10, 10)

    print("  [OK] all assertions passed")
    print("Done.")
    pygame.quit()