"""
game.py — the state machine. Ties every subsystem together.

State graph
-----------
    menu <-> shop/missions/settings     (top-level screens via MenuScreen)
    menu  -> play                       (via PLAY, or tutorial first time)
    play  <-> paused                    (P or ESC)
    play   -> dead                      (on death)
    dead  -> play                       (RETRY/RESTART)
    dead  -> menu                       (MENU)
    any   -> tutorial overlay           (REPLAY TUTORIAL in settings)
    any   -> quit                       (ESC on menu, QUIT button)

Overlays (tutorial) sit above everything and take input priority.
Game over and pause are full screens (state changes), not overlays — that
way the world stays frozen behind them with the correct death/pause visuals.

Public API
----------
    game = Game(save)
    action = game.handle_event(event)   -> None | "quit" | "fullscreen"
    game.update(dt)
    game.draw(surf)
    game.tick()                          -> call audio.tick_music() once/frame
"""

import math
import random
import pygame

import save as save_mod
import audio
import shop
from config import (
    WIDTH, HEIGHT,
    COLOR_ACCENT, COLOR_GOLD, COLOR_GREEN, COLOR_PURPLE, COLOR_PINK,
    COLOR_WHITE, COLOR_BG,
    PLAYER_RADIUS, NEAR_MISS_RADIUS,
    COMBO_BASE_POINTS, HEAT_METER_MAX,
    DIFFICULTY_RAMP_TIME, LEVEL_INTERVAL, MAX_LEVEL,
    SPAWN_INTERVAL_BASE, SPAWN_INTERVAL_MAX, SPAWN_INTERVAL_JITTER,
    FALL_SPEED_BASE, FALL_SPEED_MAX,
    BLOCK_MIN_W, BLOCK_MAX_W, BLOCK_MIN_H, BLOCK_MAX_H,
    SWEEPER_CHANCE_MAX, SWEEPER_SPEED_MIN, SWEEPER_SPEED_MAX,
    LASER_UNLOCK_LEVEL, LASER_INTERVAL_MIN, LASER_INTERVAL_MAX,
    LASER_Y_MIN, LASER_Y_MAX,
    POWERUP_INTERVAL_MIN, POWERUP_INTERVAL_MAX, POWERUP_WEIGHTS,
    POWERUP_RADIUS,
    SLOWMO_DURATION, SLOWMO_WORLD_SCALE, SLOWMO_PLAYER_SCALE,
    MULT_DURATION, MULT_FACTOR,
    GEM_VALUE, DASH_COIN_DROP, COIN_BASE_VALUE, COIN_LIFETIME,
    OVERCHARGE_COIN_PER_BLOCK,
    SCORE_PER_SECOND,
    SHAKE_ON_DEATH, SHAKE_ON_SHIELD, SHAKE_ON_NEAR_MISS, SHAKE_ON_COMBO,
    SHAKE_DECAY, FLASH_ON_DEATH, FLASH_DECAY,
    GRID_SCROLL_SPEED, GRID_SIZE,
    NEON_PALETTE,
)
from visuals import (
    StarField, draw_grid, draw_vignette, draw_scanlines,
    screen_shake_offset,
)
from entities import Block, PowerUp, Laser, Coin, Particle, FloatText, ShockWave
from player import Player
from missions import check_progress, mission_label
from shop import get_active_character, current_effect
from ui import (
    MenuScreen, ShopScreen, MissionsScreen, SettingsScreen,
    PauseOverlay, GameOverOverlay, TutorialOverlay, HUD,
)


# ============================================================ helpers
def circle_rect_collide(cx, cy, cr, rect):
    nx = max(rect.left, min(cx, rect.right))
    ny = max(rect.top, min(cy, rect.bottom))
    dx, dy = cx - nx, cy - ny
    return dx * dx + dy * dy < cr * cr


def dist_to_rect(cx, cy, rect):
    nx = max(rect.left, min(cx, rect.right))
    ny = max(rect.top, min(cy, rect.bottom))
    return math.hypot(cx - nx, cy - ny)


# ============================================================ Game
class Game:
    def __init__(self, save):
        self.save = save
        self.hud = HUD()
        self.starfield = StarField()
        self._init_runtime_state()
        self.state = "menu"
        self.screen = MenuScreen(save)
        self.tutorial_overlay = None
        self.pending_start = False

        audio.apply_settings(save.get("settings", {}))
        audio.play_menu_music()

    # ---------------------------------------------------- runtime state
    def _init_runtime_state(self):
        self.player = None
        self.blocks = []
        self.powerups = []
        self.lasers = []
        self.coins = []
        self.particles = []
        self.texts = []
        self.shockwaves = []

        self.time = 0.0
        self.time_score = 0.0
        self.score_bonus = 0
        self.score = 0
        self.run_coins = 0
        self.combo = 0
        self.combo_timer = 0.0
        self.level = 1
        self.next_level_t = LEVEL_INTERVAL
        self.shake = 0.0
        self.flash = 0.0
        self.grid_scroll = 0.0
        self.slowmo_timer = 0.0
        self.mult_timer = 0.0
        self.dead_timer = 0.0

        self.spawn_timer = 0.7
        self.power_timer = 6.0
        self.laser_timer = 4.0

        self.has_dashed = False
        self.time_since_near_miss = 0.0
        self.run_metrics = {
            "score": 0,
            "run_coins": 0,
            "run_near_misses": 0,
            "run_dashes": 0,
            "run_time": 0.0,
            "run_overcharges": 0,
            "run_gems": 0,
            "score_no_dash": 0,
        }
        self._last_mission_check = 0.0
        self._run_powerup_kinds = set()

    # ---------------------------------------------------- state transitions
    def _goto(self, state, screen=None):
        self.state = state
        self.screen = screen
        if state in ("menu", "shop", "missions", "settings"):
            audio.play_menu_music()
        elif state == "play":
            audio.play_gameplay_music()

    def _goto_menu(self):
        self._goto("menu", MenuScreen(self.save))
        save_mod.write_save(self.save)

    def _start_from_menu(self):
        if not self.save.get("settings", {}).get("tutorial_seen", False):
            self.tutorial_overlay = TutorialOverlay()
            self.pending_start = True
            return
        self.start_run()

    def start_run(self):
        self._init_runtime_state()
        char = get_active_character(self.save)
        self.player = Player(WIDTH / 2, HEIGHT * 0.8,
                             self.save.get("upgrades", {}), char)
        self.state = "play"
        self.screen = None
        audio.play_gameplay_music()

    def _pause(self):
        if self.state != "play":
            return
        self.state = "paused"
        self.screen = PauseOverlay()
        audio.pause_music()

    def _resume(self):
        if self.state != "paused":
            return
        self.state = "play"
        self.screen = None
        audio.resume_music()

    def _die(self):
        self.state = "dead"
        self.dead_timer = 0.0
        self.shake = SHAKE_ON_DEATH
        self.flash = FLASH_ON_DEATH
        audio.play_sfx('death')
        audio.pause_music()

        # death burst
        for _ in range(60):
            ang = random.uniform(0, math.tau)
            spd = random.uniform(80, 560)
            self.particles.append(Particle(
                self.player.x, self.player.y,
                math.cos(ang) * spd, math.sin(ang) * spd,
                random.uniform(0.4, 1.1),
                random.choice([COLOR_ACCENT, COLOR_WHITE]),
                random.uniform(2, 5)))

        # finalize run metrics
        self.run_metrics["score"] = self.score
        self.run_metrics["run_time"] = self.time
        if not self.has_dashed:
            self.run_metrics["score_no_dash"] = self.score

        # save bookkeeping
        self.save["total_runs"] = int(self.save.get("total_runs", 0)) + 1
        was_best = self.score > int(self.save.get("high_score", 0))
        if was_best:
            self.save["high_score"] = int(self.score)
        rank = save_mod.record_score(self.save, self.score)

        # missions
        completed = check_progress(self.save, self.run_metrics)
        mission_labels = [mission_label(m) for m in completed]

        # achievements that depend on run end
        self._check_timed_achievements()

        save_mod.write_save(self.save)

        self.screen = GameOverOverlay(self.save, {
            "score": self.score,
            "run_coins": self.run_coins,
            "is_new_best": was_best,
            "rank": rank,
            "missions_completed": mission_labels,
        })

    def _reset_save(self):
        self.save.clear()
        fresh = save_mod.reset_save()
        self.save.update(fresh)
        save_mod.write_save(self.save)
        audio.apply_settings(self.save["settings"])
        self._goto_menu()

    # ---------------------------------------------------- dispatch
    def dispatch(self, action):
        if not action:
            return None

        if action == "play":
            self._start_from_menu()

        elif action == "shop":
            self._goto("shop", ShopScreen(self.save))

        elif action == "missions":
            self._goto("missions", MissionsScreen(self.save))

        elif action == "settings":
            self._goto("settings", SettingsScreen(self.save))

        elif action in ("back", "menu"):
            self._goto_menu()

        elif action == "resume":
            self._resume()

        elif action == "restart":
            self.start_run()

        elif action == "quit":
            return "quit"

        elif action == "fullscreen":
            return "fullscreen"

        elif action == "replay_tutorial":
            self.tutorial_overlay = TutorialOverlay()
            self.pending_start = False

        elif action == "reset_save":
            self._reset_save()

        elif action.startswith("set_volume:"):
            try:
                _, key, val = action.split(":")
                audio.apply_settings(self.save["settings"])
                save_mod.write_save(self.save)
            except Exception:
                pass

        elif action.startswith("buy_upgrade:"):
            key = action.split(":", 1)[1]
            ok, _cost, _lvl = shop.purchase(self.save, key)
            if ok:
                audio.play_sfx('purchase')
                save_mod.write_save(self.save)
                if save_mod.unlock_achievement(self.save, "upgrade_1"):
                    audio.play_sfx('achievement')
                if isinstance(self.screen, ShopScreen):
                    self.screen._rebuild_action_buttons()

        elif action.startswith("buy_char:"):
            cid = action.split(":", 1)[1]
            if shop.purchase_character(self.save, cid):
                audio.play_sfx('purchase')
                save_mod.write_save(self.save)
                if isinstance(self.screen, ShopScreen):
                    self.screen._rebuild_action_buttons()

        elif action.startswith("select_char:"):
            cid = action.split(":", 1)[1]
            if shop.select_character(self.save, cid):
                audio.play_sfx('ui_click')
                save_mod.write_save(self.save)
                if isinstance(self.screen, ShopScreen):
                    self.screen._rebuild_action_buttons()

        return None

    # ---------------------------------------------------- events
    def handle_event(self, event):
        # tutorial overlay takes input priority
        if self.tutorial_overlay is not None:
            a = self.tutorial_overlay.handle_event(event)
            if a == "close_tutorial":
                self.save.setdefault("settings", {})["tutorial_seen"] = True
                save_mod.write_save(self.save)
                self.tutorial_overlay = None
                if self.pending_start:
                    self.pending_start = False
                    self.start_run()
            return None

        # global keys
        if event.type == pygame.KEYDOWN:
            if event.key == pygame.K_m:
                muted = audio.toggle_muted()
                self.save.setdefault("settings", {})["muted"] = muted
                return None
            if event.key in (pygame.K_F11, pygame.K_f):
                return "fullscreen"
            if event.key == pygame.K_p:
                if self.state == "play":
                    self._pause()
                elif self.state == "paused":
                    self._resume()
                return None
            if event.key == pygame.K_ESCAPE:
                if self.state == "play":
                    self._pause()
                elif self.state == "paused":
                    self._goto_menu()
                elif self.state == "dead":
                    self._goto_menu()
                elif self.state == "menu":
                    return "quit"
                else:
                    self._goto_menu()
                return None
            if event.key in (pygame.K_SPACE, pygame.K_RETURN):
                if self.state == "menu":
                    self._start_from_menu()
                    return None
                if self.state == "dead" and self.dead_timer > 0.35:
                    self.start_run()
                    return None
                if self.state == "paused":
                    self._resume()
                    return None

        # route to gameplay input vs. active screen
        if self.state == "play":
            if event.type == pygame.MOUSEBUTTONDOWN:
                if event.button == 1:
                    self._try_lmb(pygame.mouse.get_pos())
                elif event.button == 3:
                    self._try_rmb()
            return None

        if self.screen:
            a = self.screen.handle_event(event)
            if a:
                return self.dispatch(a)
        return None

    # ---------------------------------------------------- actions
    def _try_lmb(self, mouse_pos):
        if not self.player:
            return
        if self.player.overcharge_ready:
            spec = self.player.try_overcharge()
            if spec:
                self._do_overcharge(spec)
                return
        if self.player.try_dash(mouse_pos[0], mouse_pos[1]):
            self.has_dashed = True
            self.run_metrics["run_dashes"] += 1
            audio.play_sfx('dash')
            self._spawn_dash_coins()
            if save_mod.unlock_achievement(self.save, "first_dash"):
                audio.play_sfx('achievement')

    def _try_rmb(self):
        if not self.player:
            return
        if self.player.try_attract():
            audio.play_sfx('attract')
            if save_mod.unlock_achievement(self.save, "first_attract"):
                audio.play_sfx('achievement')

    def _spawn_dash_coins(self):
        n = DASH_COIN_DROP
        if n <= 0:
            return
        fx, fy = self.player.dash_from
        tx, ty = self.player.dash_to
        for i in range(n):
            f = i / max(1, n - 1)
            x = fx + (tx - fx) * f
            y = fy + (ty - fy) * f
            ang = random.uniform(-math.pi / 4, math.pi / 4) + math.pi / 2
            spd = random.uniform(30, 90)
            self.coins.append(Coin(
                x, y,
                value=self._coin_value(),
                vx=math.cos(ang) * spd,
                vy=-random.uniform(60, 110)))

    def _coin_value(self):
        val = int(current_effect(self.save, "coin_value") or COIN_BASE_VALUE)
        if self.player:
            val += int(self.player.character_mods.get("coin_value", 0))
        return max(1, val)

    def _add_coins(self, n):
        n = int(n)
        if n <= 0:
            return
        self.run_coins += n
        self.run_metrics["run_coins"] += n
        save_mod.add_coins(self.save, n)

    def _do_overcharge(self, spec):
        audio.play_sfx('overcharge')
        self.shake = max(self.shake, 18.0)
        self.flash = 0.6
        self.run_metrics["run_overcharges"] += 1

        self.shockwaves.append(ShockWave(
            spec["x"], spec["y"], spec["radius"],
            COLOR_GOLD, duration=0.6, width=6))

        kill_r = spec["damage_radius"]
        survivors = []
        for b in self.blocks:
            cx = b.x + b.w / 2
            cy = b.y + b.h / 2
            if math.hypot(cx - spec["x"], cy - spec["y"]) <= kill_r:
                for _ in range(OVERCHARGE_COIN_PER_BLOCK):
                    ang = random.uniform(0, math.tau)
                    spd = random.uniform(90, 260)
                    self.coins.append(Coin(
                        cx, cy,
                        value=self._coin_value(),
                        vx=math.cos(ang) * spd,
                        vy=math.sin(ang) * spd - 120))
            else:
                survivors.append(b)
        self.blocks = survivors

        if save_mod.unlock_achievement(self.save, "first_over"):
            audio.play_sfx('achievement')
            self._toast("First Overcharge!", COLOR_GOLD)

    # ---------------------------------------------------- toasts
    def _toast(self, text, color=COLOR_GOLD):
        self.texts.append(FloatText(
            WIDTH / 2, 140, text, color, life=2.5, vy=-15.0))

    # ---------------------------------------------------- achievements
    def _check_combo_achievements(self):
        for threshold, aid in ((10, "combo_10"),
                               (25, "combo_25"),
                               (50, "combo_50")):
            if self.combo >= threshold and save_mod.unlock_achievement(self.save, aid):
                audio.play_sfx('achievement')
                self._toast(f"x{threshold} COMBO!", COLOR_PINK)

    def _check_timed_achievements(self):
        # score thresholds
        for sc, aid in ((5000, "score_5k"),
                        (10000, "score_10k"),
                        (25000, "score_25k")):
            if self.score >= sc and save_mod.unlock_achievement(self.save, aid):
                audio.play_sfx('achievement')
                self._toast(f"Score {sc:,}", COLOR_GOLD)
        # survival
        for t, aid in ((60, "survive_60"), (120, "survive_120")):
            if self.time >= t and save_mod.unlock_achievement(self.save, aid):
                audio.play_sfx('achievement')
                self._toast(f"Survived {t}s", COLOR_ACCENT)
        # perfect 10s (no near-miss)
        if self.time_since_near_miss >= 10.0 and \
                save_mod.unlock_achievement(self.save, "perfect_10s"):
            audio.play_sfx('achievement')
            self._toast("10s without a near-miss!", COLOR_PURPLE)
        # lifetime coins
        for c, aid in ((100, "coins_100"), (1000, "coins_1000")):
            if int(self.save.get("lifetime_coins", 0)) >= c and \
                    save_mod.unlock_achievement(self.save, aid):
                audio.play_sfx('achievement')
        # total runs
        for r, aid in ((10, "runs_10"), (50, "runs_50")):
            if int(self.save.get("total_runs", 0)) >= r and \
                    save_mod.unlock_achievement(self.save, aid):
                audio.play_sfx('achievement')

    # ---------------------------------------------------- spawning
    def _spawn_block(self, speed, difficulty):
        w = random.randint(BLOCK_MIN_W, BLOCK_MAX_W)
        h = random.randint(BLOCK_MIN_H, BLOCK_MAX_H)
        x = random.randint(0, WIDTH - w)
        # avoid spawning on top of an existing high block
        for _ in range(8):
            ok = True
            for b in self.blocks:
                if b.y < 260 and not (x + w + 120 < b.x or x > b.x + b.w + 120):
                    ok = False
                    break
            if ok:
                break
            x = random.randint(0, WIDTH - w)
        vx = 0.0
        sweeper_chance = 0.0
        if difficulty > 0.35:
            sweeper_chance = SWEEPER_CHANCE_MAX * min(
                1.0, (difficulty - 0.35) / 0.5)
        if random.random() < sweeper_chance:
            vx = random.choice([-1, 1]) * random.uniform(
                SWEEPER_SPEED_MIN, SWEEPER_SPEED_MAX)
        color = random.choice(NEON_PALETTE)
        self.blocks.append(Block(x, -h, w, h, speed, color, vx))

    def _spawn_powerup(self):
        kinds = list(POWERUP_WEIGHTS.keys())
        weights = [POWERUP_WEIGHTS[k] for k in kinds]
        kind = random.choices(kinds, weights=weights, k=1)[0]
        x = random.randint(40, WIDTH - 40)
        self.powerups.append(PowerUp(x, -30, kind))

    def _collect_powerup(self, p):
        self._run_powerup_kinds.add(p.kind)
        if p.kind == 'gem':
            mult = MULT_FACTOR if self.mult_timer > 0 else 1
            self.score_bonus += GEM_VALUE * mult
            self.run_metrics["run_gems"] += 1
            audio.play_sfx('gem')
            self.texts.append(FloatText(p.x, p.y, f"+{GEM_VALUE}", COLOR_GOLD))
            self._burst(p.x, p.y, COLOR_GOLD, 16)
        elif p.kind == 'shield':
            self.player.add_shield()
            audio.play_sfx('shield')
            self.texts.append(FloatText(p.x, p.y, "SHIELD!", COLOR_GREEN))
        elif p.kind == 'slow':
            bonus = float(self.player.character_mods.get("slowmo_duration", 0))
            self.slowmo_timer = SLOWMO_DURATION + bonus
            audio.play_sfx('slow')
            self.texts.append(FloatText(p.x, p.y, "SLOW-MO", COLOR_PURPLE))
        elif p.kind == 'mult':
            self.mult_timer = MULT_DURATION
            audio.play_sfx('mult')
            self.texts.append(FloatText(p.x, p.y, "2X SCORE", COLOR_PINK))

        if len(self._run_powerup_kinds) >= 4 and \
                save_mod.unlock_achievement(self.save, "all_powerups"):
            audio.play_sfx('achievement')
            self._toast("All power-ups in one run!", COLOR_GOLD)

        self.shake = max(self.shake, 8.0)

    def _burst(self, x, y, color, n):
        for _ in range(n):
            ang = random.uniform(0, math.tau)
            spd = random.uniform(60, 260)
            self.particles.append(Particle(
                x, y,
                math.cos(ang) * spd, math.sin(ang) * spd,
                random.uniform(0.3, 0.7), color,
                random.uniform(2, 4)))

    # ---------------------------------------------------- update (play)
    def _update_play(self, dt):
        self.time += dt
        difficulty = min(1.0, self.time / DIFFICULTY_RAMP_TIME)
        slowmo = self.slowmo_timer > 0.0
        world_dt = dt * SLOWMO_WORLD_SCALE if slowmo else dt
        player_dt = dt * SLOWMO_PLAYER_SCALE if slowmo else dt

        # timers
        if self.slowmo_timer > 0: self.slowmo_timer = max(0.0, self.slowmo_timer - dt)
        if self.mult_timer > 0:   self.mult_timer = max(0.0, self.mult_timer - dt)
        if self.combo_timer > 0:
            self.combo_timer -= dt
            if self.combo_timer <= 0:
                self.combo = 0
        self.shake = max(0.0, self.shake - SHAKE_DECAY * dt)
        self.flash = max(0.0, self.flash - FLASH_DECAY * dt)
        self.grid_scroll = (self.grid_scroll + GRID_SCROLL_SPEED * dt) % GRID_SIZE
        self.time_since_near_miss += dt

        # stars accelerate with difficulty
        self.starfield.update(world_dt, 1.0 + difficulty * 1.8)

        # player
        self.player.update(player_dt, pygame.mouse.get_pos(),
                           pygame.key.get_pressed())

        # score tick
        mult = MULT_FACTOR if self.mult_timer > 0 else 1
        self.time_score += SCORE_PER_SECOND * dt * mult
        self.score = int(self.time_score) + self.score_bonus

        # level up
        if self.time >= self.next_level_t and self.level < MAX_LEVEL:
            self.level += 1
            self.next_level_t += LEVEL_INTERVAL
            self.flash = 0.5
            audio.play_sfx('level')
            self.texts.append(FloatText(
                WIDTH / 2, HEIGHT / 2 - 60,
                f"LEVEL {self.level}", COLOR_GOLD, life=1.4, vy=-30))

        # spawn blocks
        base_interval = SPAWN_INTERVAL_BASE + \
            (SPAWN_INTERVAL_MAX - SPAWN_INTERVAL_BASE) * difficulty
        base_interval *= random.uniform(1.0 - SPAWN_INTERVAL_JITTER,
                                        1.0 + SPAWN_INTERVAL_JITTER)
        self.spawn_timer -= world_dt
        if self.spawn_timer <= 0:
            self.spawn_timer = base_interval
            speed = FALL_SPEED_BASE + (FALL_SPEED_MAX - FALL_SPEED_BASE) * difficulty
            self._spawn_block(speed, difficulty)

        # spawn power-ups
        self.power_timer -= world_dt
        if self.power_timer <= 0:
            self.power_timer = random.uniform(POWERUP_INTERVAL_MIN,
                                              POWERUP_INTERVAL_MAX)
            self._spawn_powerup()

        # spawn lasers
        if self.level >= LASER_UNLOCK_LEVEL:
            self.laser_timer -= world_dt
            if self.laser_timer <= 0:
                self.laser_timer = random.uniform(LASER_INTERVAL_MIN,
                                                   LASER_INTERVAL_MAX)
                self.lasers.append(Laser(random.uniform(LASER_Y_MIN, LASER_Y_MAX)))

        # update entities
        for b in self.blocks:   b.update(world_dt)
        for p in self.powerups: p.update(world_dt)
        for l in self.lasers:   l.update(world_dt)
        for p in self.particles: p.update(world_dt)
        for t in self.texts:    t.update(world_dt)
        for sw in self.shockwaves: sw.update(world_dt)

        # coins with magnet
        mr = self.player.magnet_radius
        ppos = (self.player.x, self.player.y)
        for c in self.coins:
            c.update(world_dt, ppos, mr)

        # collisions: blocks
        for b in self.blocks:
            if circle_rect_collide(self.player.x, self.player.y,
                                   PLAYER_RADIUS, b.rect):
                if self.player.take_hit():
                    self._die()
                    return
                audio.play_sfx('break')
                self.flash = 0.35
                self.shake = max(self.shake, SHAKE_ON_SHIELD)
                b.y = HEIGHT + 200
                b.rect.y = int(b.y)
                self.shockwaves.append(ShockWave(
                    self.player.x, self.player.y, 80, COLOR_GREEN))

            # near-miss
            if not b.near and dist_to_rect(self.player.x, self.player.y,
                                           b.rect) < NEAR_MISS_RADIUS:
                b.near = True
                b.flash = 1.0
                self.combo += 1
                self.combo_timer = self.player.character_mods.get(
                    "combo_window", 0) + \
                    current_effect(self.save, "combo_window") or 1.6
                mult = MULT_FACTOR if self.mult_timer > 0 else 1
                pts = COMBO_BASE_POINTS * self.combo * mult
                self.score_bonus += pts
                self.player.add_heat(8.0)
                self.shake = max(self.shake,
                                 SHAKE_ON_NEAR_MISS + min(SHAKE_ON_COMBO, self.combo))
                audio.play_sfx('near')
                self.texts.append(FloatText(
                    self.player.x, self.player.y - 20, f"+{pts}", b.color))
                self.run_metrics["run_near_misses"] += 1
                self.time_since_near_miss = 0.0
                self._add_coins(1)
                self._check_combo_achievements()
                if save_mod.unlock_achievement(self.save, "first_blood"):
                    audio.play_sfx('achievement')
                self._burst(self.player.x, self.player.y, b.color, 9)

        # lasers
        for l in self.lasers:
            if l.firing and l.rect and circle_rect_collide(
                    self.player.x, self.player.y, PLAYER_RADIUS, l.rect):
                if self.player.take_hit():
                    self._die()
                    return
                l.done = True
                audio.play_sfx('break')
                self.flash = 0.35
                self.shake = max(self.shake, SHAKE_ON_SHIELD)

        # coin pickup
        for c in self.coins:
            if c.picked:
                continue
            if math.hypot(c.x - self.player.x, c.y - self.player.y) < 22:
                c.picked = True
                self._add_coins(c.value)
                audio.play_sfx('coin')
                self.texts.append(FloatText(
                    c.x, c.y - 18, f"+{c.value}", COLOR_GOLD, life=0.55))

        # power-up pickup
        for p in list(self.powerups):
            if circle_rect_collide(self.player.x, self.player.y,
                                   POWERUP_RADIUS, p.rect):
                self.powerups.remove(p)
                self._collect_powerup(p)

        # cleanup
        self.blocks = [b for b in self.blocks if b.y < HEIGHT + 80]
        self.powerups = [p for p in self.powerups if p.y < HEIGHT + 60]
        self.lasers = [l for l in self.lasers if not l.done]
        self.coins = [c for c in self.coins if not c.picked and c.life > 0]
        self.particles = [p for p in self.particles if p.life > 0]
        self.texts = [t for t in self.texts if t.life > 0]
        self.shockwaves = [s for s in self.shockwaves if not s.done]

        # metrics
        self.run_metrics["score"] = self.score
        self.run_metrics["run_time"] = self.time

        # achievements and missions
        self._check_timed_achievements()
        if self.time - self._last_mission_check >= 1.0:
            self._last_mission_check = self.time
            completed = check_progress(self.save, self.run_metrics)
            for m in completed:
                audio.play_sfx('mission_done')
                self._toast(f"MISSION: {mission_label(m)}", COLOR_GREEN)

    # ---------------------------------------------------- update (dead)
    def _update_dead(self, dt):
        self.dead_timer += dt
        self.shake = max(0.0, self.shake - SHAKE_DECAY * dt)
        self.flash = max(0.0, self.flash - FLASH_DECAY * dt)
        self.grid_scroll = (self.grid_scroll + GRID_SCROLL_SPEED * dt) % GRID_SIZE
        for p in self.particles: p.update(dt)
        for t in self.texts:     t.update(dt)
        for sw in self.shockwaves: sw.update(dt)
        self.particles = [p for p in self.particles if p.life > 0]
        self.texts = [t for t in self.texts if t.life > 0]
        self.shockwaves = [s for s in self.shockwaves if not s.done]

    # ---------------------------------------------------- update (all)
    def update(self, dt):
        speed = 1.0
        if self.state == "play":
            speed = 1.0 + min(1.0, self.time / DIFFICULTY_RAMP_TIME) * 1.8
        self.starfield.update(dt, speed)

        if self.state == "play":
            self._update_play(dt)
        elif self.state == "dead":
            self._update_dead(dt)

        if self.screen:
            self.screen.update(dt)
        if self.tutorial_overlay is not None:
            self.tutorial_overlay.update(dt)

    # ---------------------------------------------------- draw
    def draw(self, surf):
        ox, oy = screen_shake_offset(self.shake)

        surf.fill(COLOR_BG)
        self.starfield.draw(surf, ox, oy)
        draw_grid(surf, self.grid_scroll)

        if self.state in ("play", "paused", "dead"):
            for l in self.lasers:   l.draw(surf, ox, oy)
            for b in self.blocks:   b.draw(surf, ox, oy)
            for p in self.powerups: p.draw(surf, ox, oy)
            for c in self.coins:    c.draw(surf, ox, oy)
            for p in self.particles: p.draw(surf, ox, oy)
            for sw in self.shockwaves: sw.draw(surf, ox, oy)
            if self.player:
                self.player.draw(surf, ox, oy)
            for t in self.texts:    t.draw(surf, ox, oy)

            if self.slowmo_timer > 0 and self.state == "play":
                tint = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
                tint.fill((60, 40, 140, 45))
                surf.blit(tint, (0, 0))

        if self.state == "play":
            self.hud.draw(surf, self)

        if self.screen:
            self.screen.draw(surf)
        if self.tutorial_overlay is not None:
            self.tutorial_overlay.draw(surf)

        draw_scanlines(surf)
        draw_vignette(surf)

        if self.flash > 0.01:
            f = pygame.Surface((WIDTH, HEIGHT), pygame.SRCALPHA)
            f.fill((255, 255, 255, int(130 * self.flash)))
            surf.blit(f, (0, 0))

    def tick(self):
        audio.tick_music()