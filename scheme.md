neon_dodge/
├── main.py            ← entry point, main loop, event routing
├── config.py          ← ALL constants, tunables, upgrade/mission data   ★ FIRST
├── save.py            ← JSON persistence, default save shape
├── audio.py           ← synth music + sfx (moved from current code)
├── visuals.py         ← glow, vignette, scanlines, star field
├── entities.py        ← Block, PowerUp, Laser, Particle, Coin, FloatText
├── player.py          ← Player class: move, dash, attract, overcharge
├── missions.py        ← Mission manager: track progress, spawn new
├── shop.py            ← Upgrade manager: levels, costs, effects
├── ui.py              ← Menus, HUD, shop screen, rewards, tutorial
└── game.py            ← Game state machine (menu/play/dead/paused/...)