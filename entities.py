"""
entities.py — in-world objects.

    Block       falling rectangle, optionally sweeper, flashes on near-miss
    PowerUp     falling icon (shield / slow / gem / mult)
    Laser       horizontal beam with telegraph phase
    Coin        gold pickup with magnet attraction and spin
    Particle    short-lived physics particle (unaffected by gameplay)
    FloatText   "+5", "SHIELD!", "LEVEL 2" popups
    ShockWave   expanding ring (overcharge visual)

Contracts:
    - Every entity has .update(dt, ...) and .draw(surf, ox, oy).
    - None of them knows about the player, game state, or save data.
    - The game inspects positions and decides "collision? pickup? dead?".
"""

import math
import random
import pygame

from config import (
    WIDTH,
    NEON_PALETTE,
    COLOR_GOLD, COLOR_WHITE, COLOR_GREEN, COLOR_PURPLE, COLOR_PINK, COLOR_LASER,
    POWERUP_DRAW_SIZE, POWERUP_FALL_SPEED, POWERUP_RADIUS,
    COIN_RADIUS, COIN_FALL_SPEED, COIN_LIFETIME, COIN_BASE_VALUE,
    LASER_WARN_TIME, LASER_FIRE_TIME,
    PARTICLE_GRAVITY, PARTICLE_DRAG,
    TEXT_POPUP_LIFE,
)
from visuals import get_glow, lerp_color


# ============================================================ Block
class Block:
    """Falling rectangle. Sweepers bounce horizontally.

    Attributes the game reads:
        rect        pygame.Rect  — hit test
        near        bool         — has near-miss already fired?
        flash       float 0..1   — near-miss white flash decay
        color       RGB
    """

    def __init__(self, x, y, w, h, vy, color=None, vx=0.0):
        self.x = float(x)
        self.y = float(y)
        self.w = int(w)
        self.h = int(h)
        self.vy = float(vy)
        self.vx = float(vx)
        self.color = color if color else random.choice(NEON_PALETTE)
        self.rect = pygame.Rect(int(x), int(y), self.w, self.h)
        self.near = False
        self.flash = 0.0
        self.pulse = random.uniform(0, math.tau)

    def update(self, dt):
        self.y += self.vy * dt
        if self.vx:
            self.x += self.vx * dt
            if self.x <= 0:
                self.x, self.vx = 0.0, abs(self.vx)
            elif self.x + self.w >= WIDTH:
                self.x, self.vx = float(WIDTH - self.w), -abs(self.vx)
            self.rect.x = int(self.x)
        self.rect.y = int(self.y)
        self.pulse += dt * 6.0
        if self.flash > 0.0:
            self.flash = max(0.0, self.flash - dt * 4.0)

    def draw(self, surf, ox=0, oy=0):
        r = self.rect.move(ox, oy)
        # pulse glow color
        glow_f = 0.15 + 0.08 * (0.5 + 0.5 * math.sin(self.pulse))
        base = self.color
        if self.flash > 0.0:
            base = lerp_color(base, COLOR_WHITE, self.flash)
        pygame.draw.rect(surf,
                         tuple(int(c * glow_f) for c in base),
                         r.inflate(12, 12), border_radius=11)
        pygame.draw.rect(surf,
                         tuple(int(c * 0.32) for c in base),
                         r, border_radius=8)
        pygame.draw.rect(surf, base, r, 2, border_radius=8)


# ============================================================ PowerUp
_POWERUP_COLORS = {
    'shield': COLOR_GREEN,
    'slow':   COLOR_PURPLE,
    'gem':    COLOR_GOLD,
    'mult':   COLOR_PINK,
}


class PowerUp:
    """Falling power-up token. Draws a distinct icon per kind."""

    def __init__(self, x, y, kind):
        self.x = float(x)
        self.y = float(y)
        self.kind = kind
        self.vy = POWERUP_FALL_SPEED
        self.phase = random.uniform(0, math.tau)
        self.rect = pygame.Rect(0, 0, POWERUP_RADIUS * 2, POWERUP_RADIUS * 2)
        self.rect.center = (int(x), int(y))

    @property
    def color(self):
        return _POWERUP_COLORS.get(self.kind, COLOR_GOLD)

    def update(self, dt):
        self.y += self.vy * dt
        self.rect.centery = int(self.y)
        self.phase += dt * 4.0

    def draw(self, surf, ox=0, oy=0):
        c = self.color
        bob = math.sin(self.phase) * 3.0
        cx = int(self.x) + ox
        cy = int(self.y + bob) + oy

        g = get_glow(22, c)
        surf.blit(g, (cx - 22, cy - 22), special_flags=pygame.BLEND_RGB_ADD)

        if self.kind == 'shield':
            pygame.draw.polygon(surf, c, [
                (cx, cy - 10), (cx + 8, cy - 5), (cx + 8, cy + 5),
                (cx, cy + 10), (cx - 8, cy + 5), (cx - 8, cy - 5),
            ], 2)
        elif self.kind == 'slow':
            pygame.draw.polygon(surf, c, [(cx - 6, cy - 8), (cx + 6, cy - 8), (cx, cy + 2)], 2)
            pygame.draw.polygon(surf, c, [(cx - 6, cy + 8), (cx + 6, cy + 8), (cx, cy - 2)], 2)
        elif self.kind == 'gem':
            pygame.draw.polygon(surf, c, [
                (cx, cy - 10), (cx + 8, cy), (cx, cy + 10), (cx - 8, cy)
            ], 2)
        elif self.kind == 'mult':
            pts = []
            for i in range(10):
                a = -math.pi / 2 + i * math.pi / 5
                rad = 10 if i % 2 == 0 else 4.5
                pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
            pygame.draw.polygon(surf, c, pts, 2)


# ============================================================ Laser
class Laser:
    """Horizontal beam. Telegraphs for LASER_WARN_TIME then fires for
    LASER_FIRE_TIME. The game reads `.firing` and `.rect` for collision."""

    def __init__(self, y):
        self.y = float(y)
        self.timer = 0.0
        self.firing = False
        self.done = False
        self.rect = None

    def update(self, dt):
        self.timer += dt
        if not self.firing and self.timer >= LASER_WARN_TIME:
            self.firing = True
            self.timer = 0.0
            self.rect = pygame.Rect(0, int(self.y) - 4, WIDTH, 8)
        elif self.firing and self.timer >= LASER_FIRE_TIME:
            self.done = True

    def draw(self, surf, ox=0, oy=0):
        y = int(self.y) + oy
        if not self.firing:
            # dashed telegraph with alpha pulse
            pulse = 0.5 + 0.5 * math.sin(self.timer * 16.0)
            alpha = int(60 + 150 * pulse)
            for x in range(0, WIDTH, 30):
                s = pygame.Surface((16, 3), pygame.SRCALPHA)
                s.fill((*COLOR_LASER, alpha))
                surf.blit(s, (x + ox, y - 1))
        else:
            # full beam, brightness falls off vertically
            band = pygame.Surface((WIDTH, 30), pygame.SRCALPHA)
            for yy in range(30):
                d = abs(yy - 15) / 15.0
                a = int(200 * (1.0 - d) * (1.0 - d))
                pygame.draw.line(band, (*COLOR_LASER, a), (0, yy), (WIDTH, yy))
            surf.blit(band, (ox, y - 15))
            pygame.draw.line(surf, (255, 120, 160), (ox, y), (ox + WIDTH, y), 3)
            pygame.draw.line(surf, COLOR_WHITE,     (ox, y), (ox + WIDTH, y), 1)


# ============================================================ Coin (new)
class Coin:
    """Gold pickup. Falls under light gravity, then magnetically accelerates
    toward the player when within `magnet_radius`. Spins visually.

    The game reads:
        rect      pygame.Rect  — pickup hit test
        value     int          — points to credit (already multiplied)
        picked    bool         — game sets True after crediting
    """

    __slots__ = ("x", "y", "vx", "vy", "value", "life", "max_life",
                 "age", "rect", "picked")

    def __init__(self, x, y, value=COIN_BASE_VALUE, vx=0.0, vy=-60.0):
        self.x = float(x)
        self.y = float(y)
        self.vx = float(vx)
        self.vy = float(vy)          # small upward pop when spawned
        self.value = int(value)
        self.life = COIN_LIFETIME
        self.max_life = COIN_LIFETIME
        self.age = 0.0
        self.picked = False
        self.rect = pygame.Rect(0, 0, COIN_RADIUS * 2, COIN_RADIUS * 2)
        self.rect.center = (int(x), int(y))

    def update(self, dt, player_pos=None, magnet_radius=0.0):
        self.age += dt
        self.life -= dt

        # gravity — pull down toward COIN_FALL_SPEED terminal velocity
        if self.vy < COIN_FALL_SPEED:
            self.vy = min(COIN_FALL_SPEED, self.vy + 600.0 * dt)

        # magnet
        if player_pos is not None and magnet_radius > 0.0:
            dx = player_pos[0] - self.x
            dy = player_pos[1] - self.y
            d = math.hypot(dx, dy) or 1.0
            if d < magnet_radius:
                f = 1.0 - d / magnet_radius          # 0 far .. 1 near
                pull = 400.0 + 1800.0 * f
                self.vx += (dx / d) * pull * dt
                self.vy += (dy / d) * pull * dt
                # cancel gravity while under pull so coins actually arrive
                if self.vy > 0:
                    self.vy -= 600.0 * dt

        # light horizontal drag
        self.vx *= max(0.0, 1.0 - 3.0 * dt)

        self.x += self.vx * dt
        self.y += self.vy * dt
        self.rect.center = (int(self.x), int(self.y))

    def draw(self, surf, ox=0, oy=0):
        cx = int(self.x) + ox
        cy = int(self.y) + oy

        # fade out in last second of life
        fade = 1.0
        if self.life < 1.0:
            fade = max(0.0, self.life)

        # glow
        g = get_glow(18, COLOR_GOLD)
        surf.blit(g, (cx - 18, cy - 18), special_flags=pygame.BLEND_RGB_ADD)

        # spin — squeeze horizontally
        spin = abs(math.cos(self.age * 6.0))
        w = max(2, int(COIN_RADIUS * 2 * spin))
        h = COIN_RADIUS * 2
        r = pygame.Rect(cx - w // 2, cy - h // 2, w, h)
        col = tuple(int(c * fade) for c in COLOR_GOLD)
        pygame.draw.ellipse(surf, col, r, 2)
        if w >= 5:
            inner = pygame.Rect(cx - w // 4, cy - h // 4,
                                max(1, w // 2), max(1, h // 2))
            pygame.draw.ellipse(surf,
                                tuple(int(c * fade) for c in COLOR_WHITE),
                                inner)


# ============================================================ Particle
class Particle:
    __slots__ = ("x", "y", "vx", "vy", "life", "max_life", "color", "size")

    def __init__(self, x, y, vx, vy, life, color, size):
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.life = life
        self.max_life = life
        self.color = color
        self.size = size

    def update(self, dt):
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.vx *= (1.0 - PARTICLE_DRAG * dt)
        self.vy = self.vy * (1.0 - PARTICLE_DRAG * dt) + PARTICLE_GRAVITY * dt
        self.life -= dt

    def draw(self, surf, ox=0, oy=0):
        a = max(0.0, self.life / self.max_life)
        c = (int(self.color[0] * a), int(self.color[1] * a), int(self.color[2] * a))
        r = max(1, int(self.size * (0.4 + 0.6 * a)))
        pygame.draw.circle(surf, c, (int(self.x) + ox, int(self.y) + oy), r)


# ============================================================ FloatText
class FloatText:
    """Short-lived rising text. Uses a font injected at construction so the
    game owns font policy (here we lazily grab a default from pygame.font)."""

    _font_cache = None

    @classmethod
    def _font(cls):
        if cls._font_cache is None:
            if not pygame.font.get_init():
                pygame.font.init()
            cls._font_cache = pygame.font.SysFont("arial", 20, bold=True)
        return cls._font_cache

    def __init__(self, x, y, text, color, life=TEXT_POPUP_LIFE, vy=-55.0):
        self.x = x
        self.y = y
        self.text = text
        self.color = color
        self.life = life
        self.max_life = life
        self.vy = vy

    def update(self, dt):
        self.y += self.vy * dt
        self.life -= dt

    def draw(self, surf, ox=0, oy=0):
        a = max(0.0, self.life / self.max_life)
        s = self._font().render(self.text, True, self.color)
        s.set_alpha(int(255 * a))
        surf.blit(s, (int(self.x) - s.get_width() // 2 + ox, int(self.y) + oy))


# ============================================================ ShockWave
class ShockWave:
    """Expanding translucent ring — used for overcharge and shield-break."""

    def __init__(self, x, y, max_radius, color, duration=0.5, width=4):
        self.x = float(x)
        self.y = float(y)
        self.max_radius = float(max_radius)
        self.color = color
        self.duration = float(duration)
        self.timer = 0.0
        self.width = int(width)
        self.done = False

    def update(self, dt):
        self.timer += dt
        if self.timer >= self.duration:
            self.done = True

    def draw(self, surf, ox=0, oy=0):
        t = min(1.0, self.timer / self.duration)
        radius = int(self.max_radius * t)
        alpha = int(220 * (1.0 - t))
        if radius <= 0 or alpha <= 0:
            return
        size = radius * 2 + 8
        s = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.circle(s, (*self.color, alpha),
                           (radius + 4, radius + 4), radius, self.width)
        surf.blit(s, (int(self.x) - radius - 4 + ox, int(self.y) - radius - 4 + oy))


# ============================================================ self-test
if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    surf = pygame.display.set_mode((WIDTH, 600))

    print("Testing entities.py ...")

    # --- Block: falls, sweeper bounces, flash decays
    b = Block(100, -50, 80, 40, 400.0)
    y0 = b.y
    b.update(0.1)
    assert b.y > y0, "block didn't fall"
    assert b.rect.y == int(b.y), "block rect out of sync"

    sw = Block(0, 100, 80, 40, 0, vx=-200.0)
    sw.update(0.1)                        # would go to x=-20 → clamped to 0
    assert sw.x == 0.0 and sw.vx > 0, "sweeper didn't bounce off left wall"
    sw.update(5.0)                        # travels far right, hits wall
    assert sw.x + sw.w <= WIDTH + 0.001 and sw.vx < 0, "sweeper didn't bounce off right wall"

    b.flash = 1.0
    b.update(0.5)
    assert 0 <= b.flash < 1.0, "flash didn't decay"

    # --- PowerUp: falls, icon colors correct
    for kind in ('shield', 'slow', 'gem', 'mult'):
        p = PowerUp(200, 0, kind)
        y0 = p.y
        p.update(0.1)
        assert p.y > y0, f"power-up {kind} didn't fall"
        assert p.rect.centery == int(p.y), f"power-up {kind} rect out of sync"
    assert PowerUp(0, 0, 'gem').color == COLOR_GOLD
    assert PowerUp(0, 0, 'shield').color == COLOR_GREEN

    # --- Laser: telegraph → fire → done
    lz = Laser(300)
    assert not lz.firing and lz.rect is None
    lz.update(LASER_WARN_TIME + 0.01)
    assert lz.firing and lz.rect is not None, "laser didn't start firing"
    lz.update(LASER_FIRE_TIME + 0.01)
    assert lz.done, "laser didn't finish"

    # --- Coin: gravity then magnet
    c = Coin(400, 100, value=3)
    assert c.value == 3
    y0 = c.y
    # coin pops up for ~2 frames then falls — advance 0.5s so gravity wins
    for _ in range(10):
        c.update(0.05)
    assert c.y > y0, "coin didn't fall under gravity"

    # Place coin near player and magnet should accelerate it toward them
    c2 = Coin(100, 100)
    px, py = 150, 150
    for _ in range(30):
        c2.update(0.016, (px, py), magnet_radius=200)
    d_before = math.hypot(100 - px, 100 - py)
    d_after = math.hypot(c2.x - px, c2.y - py)
    assert d_after < d_before, "magnet didn't pull coin toward player"

    # Coin lifetime decreases; coords stay integral in rect
    c3 = Coin(50, 50)
    c3.update(0.1)
    assert c3.life < COIN_LIFETIME

    # --- Particle: dies after life
    p = Particle(0, 0, 100, -100, life=0.2, color=COLOR_GOLD, size=3)
    p.update(0.1)
    assert p.life > 0
    p.update(0.2)
    assert p.life <= 0, "particle didn't die"

    # --- FloatText: rises
    ft = FloatText(400, 300, "+5", COLOR_GOLD)
    y0 = ft.y
    ft.update(0.1)
    assert ft.y < y0, "float text didn't rise"

    # --- ShockWave: completes
    sw2 = ShockWave(400, 300, 200, COLOR_GREEN, duration=0.3)
    assert not sw2.done
    sw2.update(0.1)
    assert not sw2.done
    sw2.update(0.3)
    assert sw2.done, "shock wave didn't finish"

    # --- All draw calls work without raising
    for obj in (b, sw, PowerUp(300, 200, 'gem'), lz, c, c2, p,
                FloatText(100, 100, "TEST", COLOR_WHITE),
                ShockWave(200, 200, 100, COLOR_GOLD)):
        obj.draw(surf)
        obj.draw(surf, 15, 15)

    print("  [OK] all assertions passed")
    print("Done.")
    pygame.quit()