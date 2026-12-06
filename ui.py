"""
ui.py — all screens, widgets, and the in-game HUD.

Screens are self-contained: pass `save` in, then call
    screen.handle_event(ev)  -> action string or None
    screen.update(dt)        -> None (internal animation state)
    screen.draw(surf)        -> None

Action strings (game.py dispatches these):
    "play", "back", "menu", "shop", "missions", "settings", "quit",
    "resume", "restart", "fullscreen", "replay_tutorial", "close_tutorial",
    "reset_save",
    "buy_upgrade:<key>", "buy_char:<id>", "select_char:<id>",
    "set_volume:<key>:<float>"

The HUD is drawn during gameplay and reads a game-state object directly.
"""

import math
import pygame

from config import (
    WIDTH, HEIGHT,
    COLOR_ACCENT, COLOR_WARN, COLOR_GOLD, COLOR_PURPLE, COLOR_PINK,
    COLOR_GREEN, COLOR_WHITE, COLOR_TEXT, COLOR_TEXT_DIM, COLOR_TEXT_MUTED,
    POWERUP_DRAW_SIZE, HEAT_METER_MAX,
    DASH_MAX_CHARGES,  # for HUD fallback if player is None
    SAVE_FILE,
)
from visuals import draw_panel, get_glow, pulse, lerp_color
from shop import (
    get_all_upgrades, can_afford, is_maxed, purchase,
    is_character_owned, get_active_character,
)
from missions import ensure_missions, mission_label, mission_progress_ratio
from config import CHARACTERS, UPGRADES


# ============================================================ fonts
def _fonts():
    if not pygame.font.get_init():
        pygame.font.init()
    return {
        "huge":  pygame.font.SysFont("arial", 90, bold=True),
        "big":   pygame.font.SysFont("arial", 56, bold=True),
        "med":   pygame.font.SysFont("arial", 28, bold=True),
        "small": pygame.font.SysFont("arial", 20, bold=True),
        "tiny":  pygame.font.SysFont("arial", 14, bold=True),
    }
FONTS = _fonts()


# ============================================================ widgets
class Button:
    """Rectangular clickable with hover/pressed states."""
    def __init__(self, rect, label, action, style="primary", font=None):
        self.rect = pygame.Rect(rect)
        self.label = label
        self.action = action
        self.style = style   # "primary" (accent border) | "ghost" (dim) | "danger"
        self.font = font or FONTS["med"]
        self._hover_anim = 0.0

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self.rect.collidepoint(event.pos):
                return self.action
        return None

    def update(self, dt, mouse_pos):
        target = 1.0 if self.rect.collidepoint(mouse_pos) else 0.0
        self._hover_anim += (target - self._hover_anim) * min(1.0, dt * 18.0)

    def draw(self, surf):
        h = self._hover_anim
        if self.style == "primary":
            base = lerp_color((15, 30, 28), (25, 60, 55), h)
            border = lerp_color((0, 180, 150), COLOR_ACCENT, h)
        elif self.style == "danger":
            base = lerp_color((35, 12, 18), (60, 18, 28), h)
            border = lerp_color((180, 40, 70), COLOR_WARN, h)
        else:  # ghost
            base = lerp_color((14, 16, 24), (24, 26, 36), h)
            border = lerp_color((60, 70, 90), (120, 130, 160), h)

        draw_panel(surf, self.rect, bg=base, border=border, alpha=230, radius=8)

        col = COLOR_WHITE if h > 0.4 else (220, 230, 250)
        label = self.font.render(self.label, True, col)
        surf.blit(label, (self.rect.centerx - label.get_width() // 2,
                          self.rect.centery - label.get_height() // 2))


class Slider:
    """Horizontal volume slider. Call handle_event -> returns new value or None."""
    def __init__(self, rect, label, key, value):
        self.rect = pygame.Rect(rect)
        self.label = label
        self.key = key         # e.g. "master_volume"
        self.value = float(value)
        self._dragging = False

    def _hit_track(self, pos):
        return self.rect.collidepoint(pos)

    def _value_from_x(self, x):
        t = (x - self.rect.x) / max(1, self.rect.w)
        return max(0.0, min(1.0, t))

    def handle_event(self, event):
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
            if self._hit_track(event.pos):
                self._dragging = True
                new_v = self._value_from_x(event.pos[0])
                if abs(new_v - self.value) > 1e-6:
                    self.value = new_v
                    return self.value
        elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
            self._dragging = False
        elif event.type == pygame.MOUSEMOTION and self._dragging:
            new_v = self._value_from_x(event.pos[0])
            if abs(new_v - self.value) > 1e-6:
                self.value = new_v
                return self.value
        return None

    def draw(self, surf, mouse_pos):
        # Track
        track_r = pygame.Rect(self.rect.x, self.rect.centery - 3,
                              self.rect.w, 6)
        pygame.draw.rect(surf, (30, 34, 44), track_r, border_radius=3)
        fill_r = pygame.Rect(track_r.x, track_r.y,
                             int(track_r.w * self.value), track_r.h)
        pygame.draw.rect(surf, COLOR_ACCENT, fill_r, border_radius=3)
        # Knob
        kx = track_r.x + int(track_r.w * self.value)
        ky = track_r.centery
        hover = self._dragging or self.rect.inflate(0, 20).collidepoint(mouse_pos)
        rad = 9 if hover else 7
        pygame.draw.circle(surf, COLOR_WHITE, (kx, ky), rad)
        pygame.draw.circle(surf, COLOR_ACCENT, (kx, ky), rad, 2)

        # Label + value
        lab = FONTS["small"].render(self.label, True, COLOR_TEXT)
        surf.blit(lab, (self.rect.x, self.rect.y - 22))
        val = FONTS["small"].render(f"{int(self.value * 100)}%", True, COLOR_TEXT_DIM)
        surf.blit(val, (self.rect.right - val.get_width(), self.rect.y - 22))


# ============================================================ small helpers
def _draw_coin_badge(surf, x, y, amount, font=None):
    """Gold coin + integer counter. Anchors to the right edge at (x, y)."""
    font = font or FONTS["med"]
    txt = font.render(str(int(amount)), True, COLOR_GOLD)
    ix = x - txt.get_width()
    surf.blit(txt, (ix, y))
    cx = ix - 14
    cy = y + txt.get_height() // 2
    g = get_glow(14, COLOR_GOLD)
    surf.blit(g, (cx - 14, cy - 14), special_flags=pygame.BLEND_RGB_ADD)
    pygame.draw.circle(surf, COLOR_GOLD, (cx, cy), 8, 2)
    pygame.draw.circle(surf, (255, 245, 200), (cx, cy), 3)


def _draw_title_bar(surf, title, save, back_action="back"):
    """Common top strip: title on left, coin count + Back on right."""
    draw_panel(surf, pygame.Rect(0, 0, WIDTH, 64),
               bg=(10, 12, 20), border=None, alpha=230, radius=0)
    t = FONTS["med"].render(title, True, COLOR_ACCENT)
    surf.blit(t, (24, 18))

    # coins
    _draw_coin_badge(surf, WIDTH - 160, 18, save.get("coins", 0))

    # Back button
    return Button(
        pygame.Rect(WIDTH - 120, 14, 100, 36),
        "BACK", back_action, style="ghost", font=FONTS["small"],
    )


# ============================================================ HUD
class HUD:
    """Draws over the playing field. Stateless — reads from game each frame."""

    def draw(self, surf, game):
        player = game.player
        save = game.save

        # ---- score (top-left)
        score = FONTS["big"].render(str(game.score), True, COLOR_TEXT)
        surf.blit(score, (24, 16))

        # Dash charges: dots under score
        if player:
            cx, cy = 24, 80
            for i in range(player.max_dash_charges):
                filled = i < player.dash_charges
                color = COLOR_ACCENT if filled else (40, 50, 60)
                pygame.draw.circle(surf, color, (cx + i * 18, cy), 6)
                if filled:
                    glow = get_glow(10, COLOR_ACCENT)
                    surf.blit(glow, (cx + i * 18 - 10, cy - 10),
                              special_flags=pygame.BLEND_RGB_ADD)

            # Heat bar
            if player.heat > 0:
                ratio = min(1.0, player.heat / HEAT_METER_MAX)
                bar = pygame.Rect(24, 100, 140, 6)
                pygame.draw.rect(surf, (30, 34, 44), bar, border_radius=3)
                fill = pygame.Rect(bar.x, bar.y, int(bar.w * ratio), bar.h)
                col = COLOR_GOLD if ratio < 1 else (255, 245, 180)
                pygame.draw.rect(surf, col, fill, border_radius=3)
                if ratio >= 1.0:
                    ready = FONTS["tiny"].render(
                        "OVERCHARGE READY — LMB",
                        True, COLOR_GOLD)
                    surf.blit(ready, (24, 112))

        # ---- best + coins (top-right)
        h = FONTS["small"].render(f"BEST {save.get('high_score', 0)}",
                                  True, COLOR_TEXT_DIM)
        surf.blit(h, (WIDTH - h.get_width() - 24, 26))
        lv = FONTS["tiny"].render(f"LV {game.level}", True, COLOR_GOLD)
        surf.blit(lv, (WIDTH - lv.get_width() - 24, 50))

        # Coins earned this run
        _draw_coin_badge(surf, WIDTH - 24, 76, game.run_coins, FONTS["small"])

        # ---- combo (top-center)
        if game.combo >= 2:
            p = pulse()
            col = (255, int(180 + 75 * p), 60)
            cmb = FONTS["med"].render(f"x{game.combo} COMBO", True, col)
            surf.blit(cmb, (WIDTH // 2 - cmb.get_width() // 2, 16))

        # ---- active power-ups (bottom-left, stacked)
        x, y = 24, HEIGHT - 100
        if player and player.shield_count > 0:
            t = FONTS["tiny"].render(f"SHIELD x{player.shield_count}",
                                     True, COLOR_GREEN)
            surf.blit(t, (x, y)); y += 20
        if game.slowmo_timer > 0:
            t = FONTS["tiny"].render(f"SLOW-MO {game.slowmo_timer:.1f}s",
                                     True, COLOR_PURPLE)
            surf.blit(t, (x, y)); y += 20
        if game.mult_timer > 0:
            t = FONTS["tiny"].render(f"2X SCORE {game.mult_timer:.1f}s",
                                     True, COLOR_PINK)
            surf.blit(t, (x, y)); y += 20

        # ---- control hint (bottom-right)
        hint = FONTS["tiny"].render(
            "LMB dash  ·  RMB attract  ·  P pause",
            True, (60, 70, 90))
        surf.blit(hint, (WIDTH - hint.get_width() - 24, HEIGHT - 28))


# ============================================================ Main menu
class MenuScreen:
    def __init__(self, save):
        self.save = save
        self.buttons = [
            Button((WIDTH // 2 - 130, 340, 260, 52), "PLAY",   "play",   "primary"),
            Button((WIDTH // 2 - 130, 404, 260, 44), "SHOP",   "shop",   "ghost"),
            Button((WIDTH // 2 - 130, 458, 260, 44), "MISSIONS", "missions", "ghost"),
            Button((WIDTH // 2 - 130, 512, 260, 44), "SETTINGS", "settings", "ghost"),
        ]

    def handle_event(self, event):
        for b in self.buttons:
            a = b.handle_event(event)
            if a:
                return a
        return None

    def update(self, dt):
        mp = pygame.mouse.get_pos()
        for b in self.buttons:
            b.update(dt, mp)

    def draw(self, surf):
        # Title
        p = pulse()
        col = lerp_color(COLOR_ACCENT, (150, 255, 235), p * 0.5)
        t = FONTS["huge"].render("NEON DODGE", True, col)
        surf.blit(t, (WIDTH // 2 - t.get_width() // 2, 90))

        sub = FONTS["med"].render("2.2 · SYNTHWAVE", True, COLOR_PURPLE)
        surf.blit(sub, (WIDTH // 2 - sub.get_width() // 2, 195))

        # Coins + Best
        _draw_coin_badge(surf, WIDTH - 24, 18, self.save.get("coins", 0))
        best = FONTS["small"].render(
            f"BEST {self.save.get('high_score', 0)}", True, COLOR_TEXT_DIM)
        surf.blit(best, (WIDTH - best.get_width() - 24, 50))

        for b in self.buttons:
            b.draw(surf)

        # Footer
        foot = FONTS["tiny"].render(
            "CLICK or SPACE to start  ·  F11 fullscreen  ·  ESC quit",
            True, COLOR_TEXT_MUTED)
        surf.blit(foot, (WIDTH // 2 - foot.get_width() // 2, HEIGHT - 30))


# ============================================================ Shop
class ShopScreen:
    TAB_UPGRADES = "upgrades"
    TAB_CHARACTERS = "characters"

    CARD_W = WIDTH - 120
    CARD_H = 90
    CARD_GAP = 12
    VIEW_TOP = 120
    VIEW_BOTTOM = HEIGHT - 64
    VIEW_H = VIEW_BOTTOM - VIEW_TOP

    def __init__(self, save):
        self.save = save
        self.tab = self.TAB_UPGRADES
        self.scroll_y = 0.0
        self.buttons = [
            Button((WIDTH - 120, 14, 100, 36), "BACK", "back",
                   "ghost", FONTS["small"]),
        ]
        self.tab_buttons = [
            Button((60, 78, 140, 34), "UPGRADES", "__tab_upgrades",
                   "primary", FONTS["small"]),
            Button((208, 78, 140, 34), "CHARACTERS", "__tab_characters",
                   "ghost", FONTS["small"]),
        ]
        self._rebuild_action_buttons()

    # ---------- helpers
    def _content_height(self):
        n = len(UPGRADES) if self.tab == self.TAB_UPGRADES else len(CHARACTERS)
        return n * (self.CARD_H + self.CARD_GAP) + 20

    def _clamp_scroll(self):
        max_scroll = max(0, self._content_height() - self.VIEW_H)
        self.scroll_y = max(0.0, min(self.scroll_y, max_scroll))

    def _card_rect(self, idx):
        y = self.VIEW_TOP + idx * (self.CARD_H + self.CARD_GAP) - int(self.scroll_y)
        return pygame.Rect(60, y, self.CARD_W, self.CARD_H)

    def _rebuild_action_buttons(self):
        """Each card has a Buy/Equip button; rebuild these on tab change."""
        self.action_buttons = []
        if self.tab == self.TAB_UPGRADES:
            infos = get_all_upgrades(self.save)
            for idx, info in enumerate(infos):
                r = self._card_rect(idx)
                if not info["is_maxed"]:
                    btn = Button((r.right - 130, r.y + 25, 110, 40),
                                 f"BUY {info['next_cost']}",
                                 f"buy_upgrade:{info['key']}",
                                 "primary", FONTS["small"])
                    self.action_buttons.append(btn)
        else:
            owned = self.save.get("characters_owned", [])
            active = self.save.get("character", "default")
            for idx, c in enumerate(CHARACTERS):
                r = self._card_rect(idx)
                if c["id"] in owned:
                    if c["id"] == active:
                        self.action_buttons.append(None)  # already equipped
                    else:
                        self.action_buttons.append(Button(
                            (r.right - 130, r.y + 25, 110, 40),
                            "EQUIP", f"select_char:{c['id']}",
                            "primary", FONTS["small"]))
                else:
                    self.action_buttons.append(Button(
                        (r.right - 130, r.y + 25, 110, 40),
                        f"BUY {c['cost']}", f"buy_char:{c['id']}",
                        "primary", FONTS["small"]))

    # ---------- event
    def handle_event(self, event):
        for b in self.buttons:
            a = b.handle_event(event)
            if a:
                return a

        for b in self.tab_buttons:
            a = b.handle_event(event)
            if a == "__tab_upgrades":
                self.tab = self.TAB_UPGRADES
                self.scroll_y = 0.0
                self._rebuild_action_buttons()
                return None
            if a == "__tab_characters":
                self.tab = self.TAB_CHARACTERS
                self.scroll_y = 0.0
                self._rebuild_action_buttons()
                return None

        # action buttons (some slots may be None)
        for b in self.action_buttons:
            if b is None:
                continue
            a = b.handle_event(event)
            if a:
                return a

        # scroll
        if event.type == pygame.MOUSEWHEEL:
            self.scroll_y -= event.y * 40
            self._clamp_scroll()
            self._rebuild_action_buttons()  # y positions moved
        return None

    def update(self, dt):
        mp = pygame.mouse.get_pos()
        for b in self.buttons + self.tab_buttons:
            b.update(dt, mp)
        for b in self.action_buttons:
            if b is not None:
                b.update(dt, mp)

    # ---------- draw
    def draw(self, surf):
        draw_panel(surf, pygame.Rect(0, 0, WIDTH, 64),
                   bg=(10, 12, 20), border=None, alpha=230, radius=0)
        title = FONTS["med"].render("SHOP", True, COLOR_ACCENT)
        surf.blit(title, (24, 18))
        _draw_coin_badge(surf, WIDTH - 160, 18, self.save.get("coins", 0))
        for b in self.buttons:
            b.draw(surf)

        # tabs
        for tb in self.tab_buttons:
            tb.style = ("primary"
                        if (tb.action == "__tab_upgrades"
                            and self.tab == self.TAB_UPGRADES)
                        or (tb.action == "__tab_characters"
                            and self.tab == self.TAB_CHARACTERS)
                        else "ghost")
            tb.draw(surf)

        # clip region for cards
        clip = pygame.Rect(0, self.VIEW_TOP - 4,
                           WIDTH, self.VIEW_H + 8)
        old_clip = surf.get_clip()
        surf.set_clip(clip)

        if self.tab == self.TAB_UPGRADES:
            self._draw_upgrade_cards(surf)
        else:
            self._draw_character_cards(surf)

        surf.set_clip(old_clip)

        # scroll indicator
        if self._content_height() > self.VIEW_H:
            bar_h = max(20, int(self.VIEW_H * self.VIEW_H / self._content_height()))
            scrollable = self._content_height() - self.VIEW_H
            t = self.scroll_y / scrollable if scrollable > 0 else 0
            bar_y = self.VIEW_TOP + int((self.VIEW_H - bar_h) * t)
            pygame.draw.rect(surf, (40, 50, 70),
                             (WIDTH - 8, bar_y, 4, bar_h), border_radius=2)

        # footer hint
        if self.tab == self.TAB_UPGRADES:
            hint = FONTS["tiny"].render(
                "Scroll to see more  ·  upgrades apply to your next run",
                True, COLOR_TEXT_MUTED)
            surf.blit(hint, (WIDTH // 2 - hint.get_width() // 2, HEIGHT - 30))

    def _draw_upgrade_cards(self, surf):
        infos = get_all_upgrades(self.save)
        for idx, info in enumerate(infos):
            r = self._card_rect(idx)
            if r.y + r.h < self.VIEW_TOP - 20 or r.y > HEIGHT:
                continue
            self._draw_upgrade_card(surf, r, info)

        for b in self.action_buttons:
            if b is not None:
                b.draw(surf)

    def _draw_upgrade_card(self, surf, r, info):
        affordable = info["can_afford"]
        border = COLOR_ACCENT if affordable else (50, 60, 80)
        draw_panel(surf, r, bg=(12, 16, 26), border=border, alpha=235, radius=10)

        # icon
        icon_font = FONTS["big"]
        icon = icon_font.render(info["icon"], True, COLOR_ACCENT)
        surf.blit(icon, (r.x + 20, r.y + 18))

        # label + level
        lab = FONTS["med"].render(info["label"], True, COLOR_TEXT)
        surf.blit(lab, (r.x + 90, r.y + 12))
        lv_txt = f"LV {info['level']}/{info['max_level']}"
        lv = FONTS["small"].render(lv_txt, True, COLOR_TEXT_DIM)
        surf.blit(lv, (r.x + 90, r.y + 46))

        # desc
        desc = FONTS["tiny"].render(info["desc"], True, COLOR_TEXT_MUTED)
        surf.blit(desc, (r.x + 90, r.y + 66))

        # current vs next effect
        if info["is_maxed"]:
            top = FONTS["small"].render("MAXED", True, COLOR_GOLD)
            surf.blit(top, (r.right - 180, r.y + 36))
        else:
            cur = info["current_effect"]
            nxt = info["next_effect"]
            arrow = FONTS["small"].render(
                f"{cur} → {nxt}", True,
                COLOR_ACCENT if affordable else COLOR_TEXT_DIM)
            surf.blit(arrow, (r.right - 180, r.y + 36))


    def _draw_character_cards(self, surf):
        owned = self.save.get("characters_owned", [])
        active = self.save.get("character", "default")
        for idx, c in enumerate(CHARACTERS):
            r = self._card_rect(idx)
            if r.y + r.h < self.VIEW_TOP - 20 or r.y > HEIGHT:
                continue
            is_owned = c["id"] in owned
            is_active = c["id"] == active

            border = COLOR_ACCENT if is_active else (
                (60, 70, 90) if is_owned else (50, 60, 80))
            draw_panel(surf, r, bg=(12, 16, 26), border=border, alpha=235, radius=10)

            # Avatar
            cx, cy = r.x + 46, r.centery
            col = c["color"]
            g = get_glow(28, col)
            surf.blit(g, (cx - 28, cy - 28), special_flags=pygame.BLEND_RGB_ADD)
            pygame.draw.circle(surf, (235, 255, 250), (cx, cy), 12)
            pygame.draw.circle(surf, col, (cx, cy), 16, 2)

            # name + mods
            nm = FONTS["med"].render(c["name"], True, COLOR_TEXT)
            surf.blit(nm, (r.x + 90, r.y + 16))
            mods = ", ".join(f"{k} +{v}" for k, v in c.get("mods", {}).items())
            mods_txt = FONTS["tiny"].render(
                mods or "baseline stats", True, COLOR_TEXT_MUTED)
            surf.blit(mods_txt, (r.x + 90, r.y + 50))

            if is_active:
                tag = FONTS["small"].render("ACTIVE", True, COLOR_ACCENT)
                surf.blit(tag, (r.right - 90, r.y + 36))

        for b in self.action_buttons:
            if b is not None:
                b.draw(surf)


# ============================================================ Missions
class MissionsScreen:
    def __init__(self, save):
        self.save = save
        ensure_missions(save)
        self.buttons = [
            Button((WIDTH - 120, 14, 100, 36), "BACK", "back",
                   "ghost", FONTS["small"]),
        ]

    def handle_event(self, event):
        for b in self.buttons:
            a = b.handle_event(event)
            if a:
                return a
        return None

    def update(self, dt):
        mp = pygame.mouse.get_pos()
        for b in self.buttons:
            b.update(dt, mp)

    def draw(self, surf):
        draw_panel(surf, pygame.Rect(0, 0, WIDTH, 64),
                   bg=(10, 12, 20), border=None, alpha=230, radius=0)
        t = FONTS["med"].render("MISSIONS", True, COLOR_ACCENT)
        surf.blit(t, (24, 18))
        _draw_coin_badge(surf, WIDTH - 160, 18, self.save.get("coins", 0))
        for b in self.buttons:
            b.draw(surf)

        missions = ensure_missions(self.save)
        for i, m in enumerate(missions):
            r = pygame.Rect(60, 120 + i * 130, WIDTH - 120, 110)
            self._draw_mission_card(surf, r, m)

        hint = FONTS["tiny"].render(
            "Complete missions for bonus coins  ·  new missions appear instantly",
            True, COLOR_TEXT_MUTED)
        surf.blit(hint, (WIDTH // 2 - hint.get_width() // 2, HEIGHT - 30))

    def _draw_mission_card(self, surf, r, m):
        ratio = mission_progress_ratio(m)
        draw_panel(surf, r, bg=(12, 16, 26), border=(40, 50, 70),
                   alpha=230, radius=10)

        # Label
        label = FONTS["med"].render(mission_label(m), True, COLOR_TEXT)
        surf.blit(label, (r.x + 24, r.y + 16))

        # Reward badge
        reward = FONTS["small"].render(f"+{m['reward']}", True, COLOR_GOLD)
        surf.blit(reward, (r.right - 24 - reward.get_width(), r.y + 20))

        # Progress bar
        bar = pygame.Rect(r.x + 24, r.y + 66, r.w - 48, 12)
        pygame.draw.rect(surf, (30, 34, 44), bar, border_radius=6)
        fill = pygame.Rect(bar.x, bar.y, int(bar.w * ratio), bar.h)
        col = COLOR_ACCENT if ratio < 1 else COLOR_GOLD
        pygame.draw.rect(surf, col, fill, border_radius=6)

        # Progress text
        ptxt = FONTS["tiny"].render(
            f"{int(m['progress'])} / {int(m['target'])}", True, COLOR_TEXT_DIM)
        surf.blit(ptxt, (r.x + 24, r.y + 84))


# ============================================================ Settings
class SettingsScreen:
    def __init__(self, save):
        self.save = save
        s = save.setdefault("settings", {})
        self.buttons = [
            Button((WIDTH - 120, 14, 100, 36), "BACK", "back",
                   "ghost", FONTS["small"]),
            Button((WIDTH // 2 - 120, 460, 240, 42), "REPLAY TUTORIAL",
                   "replay_tutorial", "ghost", FONTS["small"]),
            Button((WIDTH // 2 - 120, 512, 240, 42), "RESET ALL PROGRESS",
                   "reset_save", "danger", FONTS["small"]),
        ]
        self.sliders = [
            Slider((240, 160, 320, 8), "Master Volume", "master_volume",
                   s.get("master_volume", 0.8)),
            Slider((240, 220, 320, 8), "Music Volume", "music_volume",
                   s.get("music_volume", 0.55)),
            Slider((240, 280, 320, 8), "SFX Volume", "sfx_volume",
                   s.get("sfx_volume", 0.9)),
        ]
        self.fullscreen_btn = Button(
            (WIDTH // 2 - 120, 340, 240, 44), "TOGGLE FULLSCREEN",
            "fullscreen", "ghost", FONTS["small"])

    def handle_event(self, event):
        for b in self.buttons + [self.fullscreen_btn]:
            a = b.handle_event(event)
            if a:
                return a
        for sl in self.sliders:
            new_v = sl.handle_event(event)
            if new_v is not None:
                self.save["settings"][sl.key] = new_v
                return f"set_volume:{sl.key}:{new_v:.3f}"
        return None

    def update(self, dt):
        mp = pygame.mouse.get_pos()
        for b in self.buttons + [self.fullscreen_btn]:
            b.update(dt, mp)

    def draw(self, surf):
        draw_panel(surf, pygame.Rect(0, 0, WIDTH, 64),
                   bg=(10, 12, 20), border=None, alpha=230, radius=0)
        t = FONTS["med"].render("SETTINGS", True, COLOR_ACCENT)
        surf.blit(t, (24, 18))
        for b in self.buttons:
            b.draw(surf)

        mp = pygame.mouse.get_pos()
        for sl in self.sliders:
            sl.draw(surf, mp)

        # Fullscreen state label
        s = self.save.get("settings", {})
        is_fs = s.get("fullscreen", False)
        state = FONTS["small"].render(
            f"Fullscreen: {'ON' if is_fs else 'OFF'}",
            True, COLOR_ACCENT if is_fs else COLOR_TEXT_DIM)
        surf.blit(state, (WIDTH // 2 - state.get_width() // 2, 400))
        self.fullscreen_btn.draw(surf)

        # Danger hint
        hint = FONTS["tiny"].render(
            "Reset will erase all progress — save is deleted immediately",
            True, (180, 80, 100))
        surf.blit(hint, (WIDTH // 2 - hint.get_width() // 2, 566))


# ============================================================ Pause overlay
class PauseOverlay:
    def __init__(self):
        self.buttons = [
            Button((WIDTH // 2 - 120, 260, 240, 46), "RESUME",   "resume",   "primary"),
            Button((WIDTH // 2 - 120, 316, 240, 42), "RESTART",  "restart",  "ghost"),
            Button((WIDTH // 2 - 120, 368, 240, 42), "MENU",     "menu",     "ghost"),
            Button((WIDTH // 2 - 120, 420, 240, 42), "QUIT",     "quit",     "danger"),
        ]

    def handle_event(self, event):
        for b in self.buttons:
            a = b.handle_event(event)
            if a:
                return a
        return None

    def update(self, dt):
        mp = pygame.mouse.get_pos()
        for b in self.buttons:
            b.update(dt, mp)

    def draw(self, surf):
        ov = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 170))
        surf.blit(ov, (0, 0))
        t = FONTS["huge"].render("PAUSED", True, COLOR_ACCENT)
        surf.blit(t, (WIDTH // 2 - t.get_width() // 2, 130))
        for b in self.buttons:
            b.draw(surf)


# ============================================================ Game over / rewards
class GameOverOverlay:
    def __init__(self, save, run_stats):
        """run_stats keys: score, run_coins, is_new_best, rank,
        missions_completed (list of label strings)"""
        self.save = save
        self.rs = run_stats
        self.buttons = [
            Button((WIDTH // 2 - 120, 430, 240, 46), "RETRY", "restart", "primary"),
            Button((WIDTH // 2 - 120, 486, 240, 42), "MENU",  "menu",    "ghost"),
        ]

    def handle_event(self, event):
        for b in self.buttons:
            a = b.handle_event(event)
            if a:
                return a
        return None

    def update(self, dt):
        mp = pygame.mouse.get_pos()
        for b in self.buttons:
            b.update(dt, mp)

    def draw(self, surf):
        ov = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 190))
        surf.blit(ov, (0, 0))

        title_col = COLOR_GOLD if self.rs.get("is_new_best") else COLOR_WARN
        title_txt = "NEW BEST!" if self.rs.get("is_new_best") else "GAME OVER"
        t = FONTS["big"].render(title_txt, True, title_col)
        surf.blit(t, (WIDTH // 2 - t.get_width() // 2, 90))

        # Score
        score = FONTS["huge"].render(str(self.rs.get("score", 0)),
                                     True, COLOR_WHITE)
        surf.blit(score, (WIDTH // 2 - score.get_width() // 2, 160))
        sc_lab = FONTS["tiny"].render("SCORE", True, COLOR_TEXT_MUTED)
        surf.blit(sc_lab, (WIDTH // 2 - sc_lab.get_width() // 2, 250))

        # Coins earned this run
        c = self.rs.get("run_coins", 0)
        coin_s = FONTS["med"].render(f"+{c} coins", True, COLOR_GOLD)
        surf.blit(coin_s, (WIDTH // 2 - coin_s.get_width() // 2, 285))

        # Rank
        rank = self.rs.get("rank", 0)
        if rank:
            rtxt = FONTS["small"].render(
                f"Leaderboard #{rank}", True, COLOR_ACCENT)
            surf.blit(rtxt, (WIDTH // 2 - rtxt.get_width() // 2, 325))

        # Missions completed this run
        done = self.rs.get("missions_completed", [])
        y = 350
        for label in done[:3]:
            txt = FONTS["tiny"].render(f"[OK] {label}", True, COLOR_GREEN)
            surf.blit(txt, (WIDTH // 2 - txt.get_width() // 2, y))
            y += 20

        for b in self.buttons:
            b.draw(surf)


# ============================================================ Tutorial overlay
class TutorialOverlay:
    def __init__(self):
        self.buttons = [
            Button((WIDTH // 2 - 120, 500, 240, 44), "GOT IT",
                   "close_tutorial", "primary"),
        ]

    def handle_event(self, event):
        for b in self.buttons:
            a = b.handle_event(event)
            if a:
                return a
        if event.type == pygame.KEYDOWN and event.key in (
                pygame.K_SPACE, pygame.K_RETURN, pygame.K_ESCAPE):
            return "close_tutorial"
        return None

    def update(self, dt):
        mp = pygame.mouse.get_pos()
        for b in self.buttons:
            b.update(dt, mp)

    def draw(self, surf):
        ov = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
        ov.fill((0, 0, 0, 210))
        surf.blit(ov, (0, 0))

        t = FONTS["big"].render("HOW TO PLAY", True, COLOR_ACCENT)
        surf.blit(t, (WIDTH // 2 - t.get_width() // 2, 60))

        rows = [
            ("MOVE",       "Mouse   ·   or   WASD / Arrows", COLOR_WHITE),
            ("DASH",       "Left click   ·   burst toward cursor", COLOR_ACCENT),
            ("ATTRACT",    "Right click   ·   pull nearby pickups", COLOR_PURPLE),
            ("OVERCHARGE", "Fill heat → LMB   ·   blast nearby blocks", COLOR_GOLD),
            ("NEAR-MISS",  "Skim past blocks to build heat & combos", COLOR_PINK),
            ("POWER-UPS",  "Shield · Slow-mo · Gem · 2x Score", COLOR_GREEN),
            ("PAUSE",      "P   ·   ESC quits   ·   M mute", COLOR_TEXT_MUTED),
        ]
        y = 160
        for label, desc, col in rows:
            lab = FONTS["small"].render(label, True, col)
            surf.blit(lab, (120, y + 4))
            surf.blit(FONTS["small"].render(desc, True, (190, 200, 220)),
                      (300, y))
            y += 42

        for b in self.buttons:
            b.draw(surf)


# ============================================================ self-test
if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((WIDTH, HEIGHT))

    from copy import deepcopy
    from config import DEFAULT_SAVE

    print("Testing ui.py ...")

    save = deepcopy(DEFAULT_SAVE)
    save["coins"] = 5000

    # ---------------------------------------------------------- widget tests
    b = Button((100, 100, 200, 50), "TEST", "test_action")
    assert b.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(150, 125))) == "test_action"
    assert b.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(0, 0))) is None
    b.update(0.1, (150, 125))
    b.draw(screen)

    sl = Slider((100, 200, 200, 8), "Volume", "test_vol", 0.5)
    v = sl.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(100, 204)))
    assert v is not None and abs(v - 0.0) < 1e-6, "slider click at left = 0"
    sl.handle_event(pygame.event.Event(
        pygame.MOUSEMOTION, pos=(300, 204)))
    assert abs(sl.value - 1.0) < 1e-6, "slider drag to right = 1"
    sl.draw(screen, (150, 200))

    # ---------------------------------------------------------- menu screen
    menu = MenuScreen(save)
    a = menu.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(WIDTH // 2, 365)))
    assert a == "play", f"PLAY button -> 'play' (got {a})"
    menu.update(0.016)
    menu.draw(screen)

    # ---------------------------------------------------------- shop screen
    shop = ShopScreen(save)
    shop.update(0.016)
    shop.draw(screen)

    # tab switch
    shop.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(270, 92)))
    assert shop.tab == ShopScreen.TAB_CHARACTERS
    shop.draw(screen)

    shop.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(130, 92)))
    assert shop.tab == ShopScreen.TAB_UPGRADES
    shop.draw(screen)

    # scroll (should not error even if content is short)
    shop.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, y=-1))
    shop.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, y=1))

    # back button
    a = shop.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1,
        pos=(WIDTH - 70, 32)))
    assert a == "back", f"shop BACK -> 'back' (got {a})"

    # ---------------------------------------------------------- missions
    ms = MissionsScreen(save)
    ensure_missions(save)
    ms.update(0.016)
    ms.draw(screen)
    a = ms.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(WIDTH - 70, 32)))
    assert a == "back"

    # ---------------------------------------------------------- settings
    st = SettingsScreen(save)
    st.update(0.016)
    st.draw(screen)
    # fullscreen toggle
    a = st.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1,
        pos=(WIDTH // 2, 362)))
    assert a == "fullscreen", f"fullscreen -> 'fullscreen' (got {a})"
    # volume slider click
    a = st.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1, pos=(300, 164)))
    assert a is not None and a.startswith("set_volume:master_volume:")
    # reset button (won't actually reset — just dispatches)
    a = st.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1,
        pos=(WIDTH // 2, 533)))
    assert a == "reset_save"

    # ---------------------------------------------------------- overlays
    po = PauseOverlay()
    po.update(0.016)
    po.draw(screen)
    a = po.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1,
        pos=(WIDTH // 2, 283)))
    assert a == "resume", f"pause RESUME -> 'resume' (got {a})"

    go = GameOverOverlay(save, {
        "score": 5000, "run_coins": 87,
        "is_new_best": True, "rank": 1,
        "missions_completed": ["Score 2500 points", "Dash 20 times"],
    })
    go.update(0.016)
    go.draw(screen)
    a = go.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1,
        pos=(WIDTH // 2, 453)))
    assert a == "restart"

    tut = TutorialOverlay()
    tut.update(0.016)
    tut.draw(screen)
    a = tut.handle_event(pygame.event.Event(
        pygame.KEYDOWN, key=pygame.K_SPACE))
    assert a == "close_tutorial"
    a = tut.handle_event(pygame.event.Event(
        pygame.MOUSEBUTTONDOWN, button=1,
        pos=(WIDTH // 2, 522)))
    assert a == "close_tutorial"

    # ---------------------------------------------------------- HUD
    class _FakePlayer:
        max_dash_charges = 2
        dash_charges = 1
        heat = 60.0
        shield_count = 1
    class _FakeGame:
        score = 4321
        combo = 5
        level = 2
        run_coins = 42
        slowmo_timer = 2.3
        mult_timer = 0.0
        player = _FakePlayer()
        save = save

    HUD().draw(screen, _FakeGame())

    print("  [OK] all assertions passed")
    print("Done.")
    pygame.quit()