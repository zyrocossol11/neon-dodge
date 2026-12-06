"""
main.py — entry point.

Order of operations (all matter):
    1. pygame.mixer.pre_init  — before pygame.init, so the mixer honors
                                 our sample rate / buffer preferences.
    2. pygame.init            — initialize all subsystems.
    3. set_mode               — create the window before any blit.
    4. loading screen         — music synthesis takes ~400ms; show it.
    5. init_audio + warm_cache — synth music/SFX, pre-render glow surfaces.
    6. build Game, run loop.

The main loop is trivial — all game logic lives in game.py. This file only
owns window lifecycle (set_mode, fullscreen toggle) and clean shutdown.

Runtime commands
----------------
    F / F11   toggle fullscreen (persisted to save)
    M         mute (persisted to save)
    P         pause (during play)
    ESC       context-sensitive: quit from menu, back otherwise

Packaging
---------
    pip install pyinstaller
    pyinstaller --onefile --windowed --name "NeonDodge" main.py
    #   --windowed hides the console on Windows / macOS
    #   --onefile ships one .exe/.app
    # output: dist/NeonDodge(.exe) — the save file writes next to it
"""

import sys
import pygame

from config import (
    WIDTH, HEIGHT, FPS, TITLE,
    AUDIO_SAMPLE_RATE, AUDIO_CHANNELS, AUDIO_BUFFER,
    COLOR_BG, COLOR_ACCENT,
)
import save as save_mod
import audio
from game import Game
from visuals import warm_cache


# ============================================================ setup
def _init_pygame():
    pygame.mixer.pre_init(AUDIO_SAMPLE_RATE, -16, AUDIO_CHANNELS, AUDIO_BUFFER)
    pygame.init()
    pygame.display.set_caption(TITLE)
    pygame.font.init()

    # small neon icon
    try:
        icon = pygame.Surface((32, 32), pygame.SRCALPHA)
        pygame.draw.circle(icon, COLOR_ACCENT, (16, 16), 12)
        pygame.draw.circle(icon, (255, 255, 255), (16, 16), 4)
        pygame.display.set_icon(icon)
    except Exception:
        pass


def _set_window(fullscreen):
    """Return the new display surface, or None on failure.

    macOS + SDL 2.28 has a known issue where FULLSCREEN|SCALED fails on
    some Retina displays ("failed to create renderer"). Try combined,
    then fullscreen alone, then windowed — never crash, never spam.
    """
    if not fullscreen:
        try:
            return pygame.display.set_mode((WIDTH, HEIGHT))
        except pygame.error as e:
            print(f"[main] windowed mode failed: {e}")
            return None

    attempts = [pygame.FULLSCREEN | pygame.SCALED, pygame.FULLSCREEN]
    for flags in attempts:
        try:
            return pygame.display.set_mode((WIDTH, HEIGHT), flags)
        except pygame.error:
            pass

    # Both fullscreen modes failed — fall back to windowed, report once
    print("[main] fullscreen unavailable on this display, using windowed")
    try:
        return pygame.display.set_mode((WIDTH, HEIGHT))
    except pygame.error as e:
        print(f"[main] windowed fallback failed: {e}")
        return None


def _loading_screen(msg):
    """Briefly render a message while audio synthesizes."""
    surf = pygame.display.get_surface()
    if surf is None:
        return
    try:
        surf.fill(COLOR_BG)
        f = pygame.font.SysFont("arial", 24, bold=True)
        t = f.render(msg, True, COLOR_ACCENT)
        surf.blit(t, (WIDTH // 2 - t.get_width() // 2,
                      HEIGHT // 2 - t.get_height() // 2))
        pygame.display.flip()
    except Exception:
        pass


# ============================================================ main loop
def main():
    _init_pygame()

    # Load save first (before window) so we can restore the fullscreen preference
    save = save_mod.load_save()

    wants_fs = bool(save.get("settings", {}).get("fullscreen", False))
    screen = _set_window(wants_fs)
    fullscreen = wants_fs if screen is not None else False
    if wants_fs and not fullscreen:
        # fullscreen requested but failed — fall back and persist that
        save.setdefault("settings", {})["fullscreen"] = False
        screen = _set_window(False)

    # Audio (~400ms to synthesize tracks) with a friendly loading banner
    _loading_screen("Synthesizing audio...")
    audio_ok = audio.init_audio()
    if not audio_ok:
        print("[main] running without audio (mixer unavailable or numpy missing)")

    # Pre-render glow / vignette / scanlines so frame 1 doesn't hitch
    warm_cache()

    # Build game — reads save for upgrades, character, tutorial_seen
    game = Game(save)
    clock = pygame.time.Clock()

    running = True
    try:
        while running:
            dt = min(clock.tick(FPS) / 1000.0, 0.05)  # clamp large frames

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                    break

                action = game.handle_event(event)
                if action == "quit":
                    running = False
                    break
                elif action == "fullscreen":
                    new_screen = _set_window(not fullscreen)
                    if new_screen is not None:
                        screen = new_screen
                        fullscreen = not fullscreen
                        save.setdefault("settings", {})["fullscreen"] = fullscreen

            if not running:
                break

            game.tick()          # music queue top-up
            game.update(dt)
            game.draw(screen)
            pygame.display.flip()

    except KeyboardInterrupt:
        pass
    finally:
        # Best-effort save flush — the game also writes on key transitions,
        # so this is a safety net, not the primary persistence path.
        try:
            save_mod.write_save(save)
        except Exception:
            pass
        audio.shutdown_audio()
        pygame.quit()

    sys.exit(0)


if __name__ == "__main__":
    main()