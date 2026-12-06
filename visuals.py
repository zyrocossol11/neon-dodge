"""
visuals.py — glow, vignette, scanlines, starfield, grid, UI panels, anim helpers.

Everything here is stateless-ish drawing infrastructure. No game logic. No
knowledge of score, coins, or enemies. Just pixels.

Public API
----------
    get_glow(radius, color)             -> Surface (cached, additive-blend ready)
    get_vignette()                      -> Surface (cached, SRCALPHA)
    get_scanlines()                     -> Surface (cached, SRCALPHA)
    clear_cache()                       -> drop cached surfaces (on resolution change)

    draw_vignette(surf)
    draw_scanlines(surf)
    draw_grid(surf, scroll_y)
    draw_panel(surf, rect, ...)          -> rounded UI box with border

    screen_shake_offset(magnitude)      -> (ox, oy) integer jitter
    pulse(t_ms=None, freq=0.008)        -> 0..1 sine wave
    lerp_color(a, b, t)                 -> interpolated RGB

    Star                                -> single parallax star
    StarField                           -> manages a list of Stars

    warm_cache()                        -> pre-render surfaces used at first frame
"""

import math
import random
import pygame

from config import (
    WIDTH, HEIGHT,
    GRID_SIZE, GRID_SCROLL_SPEED,
    COLOR_GRID,
    PLAYER_COLOR,
    STAR_COUNT, STAR_SPEED_MIN, STAR_SPEED_MAX, STAR_COLORS,
)


# ============================================================ glow
_glow_cache = {}


def get_glow(radius, color):
    """Pre-rendered additive glow. Cache key = (radius, color).

    The returned surface is BLACK with a color-keyed radial falloff. Draw it
    with `special_flags=pygame.BLEND_RGB_ADD` on any background and it acts as
    a light source. Rendering is O(radius²) but only happens once per size/color.
    """
    key = (radius, color)
    cached = _glow_cache.get(key)
    if cached is not None:
        return cached

    size = radius * 2
    surf = pygame.Surface((size, size))
    surf.fill((0, 0, 0))
    r2 = radius * radius

    for y in range(size):
        dy = y - radius
        for x in range(size):
            dx = x - radius
            d2 = dx * dx + dy * dy
            if d2 >= r2:
                continue
            f = 1.0 - math.sqrt(d2) / radius
            f = f * f * f * 0.9        # cubic falloff for a soft core
            surf.set_at((x, y),
                        (int(color[0] * f),
                         int(color[1] * f),
                         int(color[2] * f)))

    _glow_cache[key] = surf
    return surf


# ============================================================ fullscreen overlays
_vignette_cache = None
_scanlines_cache = None


def get_vignette():
    """Dark radial corners. Draw last, before flash."""
    global _vignette_cache
    if _vignette_cache is not None:
        return _vignette_cache

    surf = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    cx, cy = WIDTH / 2.0, HEIGHT / 2.0
    md = math.hypot(cx, cy)

    step = 4
    for y in range(0, HEIGHT, step):
        for x in range(0, WIDTH, step):
            d = math.hypot(x - cx, y - cy) / md
            a = int(max(0.0, (d - 0.45) * 2.0) * 200)
            if a > 0:
                pygame.draw.rect(surf, (0, 0, 0, min(200, a)),
                                 (x, y, step, step))

    _vignette_cache = surf
    return surf


def get_scanlines():
    """Subtle horizontal CRT lines."""
    global _scanlines_cache
    if _scanlines_cache is not None:
        return _scanlines_cache

    surf = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
    for y in range(0, HEIGHT, 3):
        pygame.draw.line(surf, (0, 0, 0, 22), (0, y), (WIDTH, y))

    _scanlines_cache = surf
    return surf


def draw_vignette(surf):
    surf.blit(get_vignette(), (0, 0))


def draw_scanlines(surf):
    surf.blit(get_scanlines(), (0, 0))


# ============================================================ grid
def draw_grid(surf, scroll_y):
    """Scrolling parallax grid. `scroll_y` in [0, GRID_SIZE)."""
    g = GRID_SIZE
    # vertical lines
    for x in range(0, WIDTH + g, g):
        pygame.draw.line(surf, COLOR_GRID, (x, 0), (x, HEIGHT))
    # horizontal lines with offset
    y0 = int(scroll_y)
    for y in range(-g, HEIGHT + g, g):
        pygame.draw.line(surf, COLOR_GRID, (0, y + y0), (WIDTH, y + y0))


# ============================================================ UI panels
def draw_panel(surf, rect, bg=(10, 12, 20), border=(0, 255, 200),
               alpha=235, radius=10, border_w=2):
    """Rounded panel with translucent fill + accent border. Used by menus."""
    if isinstance(rect, pygame.Rect):
        r = rect
    else:
        r = pygame.Rect(rect)

    panel = pygame.Surface((r.w, r.h), pygame.SRCALPHA)
    pygame.draw.rect(panel, (*bg, alpha), panel.get_rect(),
                     border_radius=radius)
    if border_w > 0 and border is not None:
        pygame.draw.rect(panel, (*border, 255), panel.get_rect(),
                         border_w, border_radius=radius)
    surf.blit(panel, (r.x, r.y))
    return r


# ============================================================ animation helpers
def screen_shake_offset(magnitude):
    """Return (ox, oy) jitter proportional to shake magnitude.

    Callers: ox, oy = screen_shake_offset(self.shake), then add to every draw
    position. Safe at zero magnitude (returns 0,0).
    """
    if magnitude < 0.5:
        return 0, 0
    return (int(random.uniform(-magnitude, magnitude)),
            int(random.uniform(-magnitude, magnitude)))


def pulse(t_ms=None, freq=0.008):
    """Sine pulse in [0, 1]. Handy for text alpha, rings, breathing UI."""
    if t_ms is None:
        t_ms = pygame.time.get_ticks()
    return 0.5 + 0.5 * math.sin(t_ms * freq)


def lerp_color(a, b, t):
    """Linear blend between two RGB tuples. t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    return (int(a[0] + (b[0] - a[0]) * t),
            int(a[1] + (b[1] - a[1]) * t),
            int(a[2] + (b[2] - a[2]) * t))


# ============================================================ stars
class Star:
    """One parallax star. Depth `z` in [0.2, 1.0] modulates speed and brightness."""
    __slots__ = ("x", "y", "z", "size", "color")

    def __init__(self):
        self.reset(random.uniform(0, HEIGHT))

    def reset(self, y=None):
        self.x = random.uniform(0, WIDTH)
        self.y = y if y is not None else 0.0
        self.z = random.uniform(0.2, 1.0)
        self.size = 1 if self.z < 0.6 else 2
        base = random.choice(STAR_COLORS)
        brightness = 0.4 + 0.6 * self.z
        self.color = (int(base[0] * brightness),
                      int(base[1] * brightness),
                      int(base[2] * brightness))

    def update(self, dt, speed_scale=1.0):
        vy = STAR_SPEED_MIN + (STAR_SPEED_MAX - STAR_SPEED_MIN) * self.z
        self.y += vy * dt * speed_scale
        if self.y > HEIGHT + 4:
            self.reset()

    def draw(self, surf, ox=0, oy=0):
        pygame.draw.circle(surf, self.color,
                           (int(self.x) + ox, int(self.y) + oy), self.size)


class StarField:
    """Manages a group of parallax stars behind the world."""

    def __init__(self, count=STAR_COUNT):
        self.stars = [Star() for _ in range(count)]

    def update(self, dt, speed_scale=1.0):
        for s in self.stars:
            s.update(dt, speed_scale)

    def draw(self, surf, ox=0, oy=0):
        for s in self.stars:
            s.draw(surf, ox, oy)


# ============================================================ cache warmup
def warm_cache():
    """Pre-render surfaces used on frame 1 so we don't hitch on first play."""
    get_glow(46, PLAYER_COLOR)             # player core
    get_glow(22, (255, 215, 0))            # gem power-up
    get_glow(22, (0, 255, 200))            # shield
    get_glow(22, (170, 90, 255))           # slow-mo
    get_glow(22, (255, 90, 180))           # x2
    get_vignette()
    get_scanlines()


def clear_cache():
    """Drop cached surfaces — call after a window resize or fullscreen toggle
    if your resolution ever changes. (Currently the game keeps 800x600 logical,
    so this is only needed if you change WIDTH/HEIGHT at runtime.)"""
    global _vignette_cache, _scanlines_cache
    _glow_cache.clear()
    _vignette_cache = None
    _scanlines_cache = None


# ============================================================ self-test
if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((WIDTH, HEIGHT))

    print("Testing visuals.py ...")

    g = get_glow(46, PLAYER_COLOR)
    assert g.get_size() == (92, 92), "glow size wrong"
    assert g.get_at((46, 46))[1] > 100, "glow center should be bright"
    assert g.get_at((0, 0)) == (0, 0, 0), "glow corner should be black"
    # cache hit returns the same object
    assert get_glow(46, PLAYER_COLOR) is g, "glow not cached"

    v = get_vignette()
    assert v.get_size() == (WIDTH, HEIGHT)
    assert get_vignette() is v, "vignette not cached"

    s = get_scanlines()
    assert s.get_size() == (WIDTH, HEIGHT)

    sf = StarField(count=20)
    sf.update(0.016, speed_scale=2.0)
    assert all(0 <= st.z <= 1 for st in sf.stars), "star depth out of range"

    test = pygame.Surface((WIDTH, HEIGHT))
    sf.draw(test)
    draw_grid(test, 17.0)
    draw_vignette(test)
    draw_scanlines(test)
    draw_panel(test, pygame.Rect(100, 100, 200, 80))

    assert screen_shake_offset(0) == (0, 0), "zero shake should return 0,0"
    p = pulse(0)
    assert 0.0 <= p <= 1.0, "pulse out of range"
    c = lerp_color((0, 0, 0), (255, 255, 255), 0.5)
    assert c == (127, 127, 127), "lerp_color midpoint wrong"

    warm_cache()
    print("  [OK] all assertions passed")
    print("Done.")
    pygame.quit()