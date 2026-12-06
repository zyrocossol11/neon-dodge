#!/usr/bin/env python3
"""
ship.py — build a distributable for the CURRENT OS.

    python3 ship.py              full pipeline (runs debug.py all first)
    python3 ship.py --quick      skip debug tests (faster iteration)
    python3 ship.py --clean      remove build/ dist/ *.spec first

Outputs:
    Windows  ->  dist/NeonDodge.exe         + NeonDodge-windows.zip
    Linux    ->  dist/NeonDodge             + NeonDodge-linux.tar.gz
    macOS    ->  dist/NeonDodge.app         + NeonDodge-macos.zip

PyInstaller cannot cross-compile. Build on each target OS, or use the
included GitHub Actions workflow to do all three in parallel for free.

Requires:  pip install pygame numpy pyinstaller pillow
"""

import os
import sys
import shutil
import subprocess
import platform
import zipfile
import tarfile
from pathlib import Path

HERE = Path(__file__).parent.resolve()
APP_NAME = "NeonDodge"
ENTRY = "main.py"
ICON_DIR = HERE / "build_icons"


def _c(t, code):
    return f"\033[{code}m{t}\033[0m" if sys.stdout.isatty() else t
def _ok(t):    print(f"  \033[32m✓\033[0m {t}" if sys.stdout.isatty() else f"  ✓ {t}")
def _info(t):  print(f"  · {t}")
def _warn(t):  print(f"  ! {t}")
def _err(t):   print(f"  \033[31m✗\033[0m {t}" if sys.stdout.isatty() else f"  ✗ {t}")
def _head(t):  print(f"\n\033[1m{t}\033[0m" if sys.stdout.isatty() else f"\n{t}")


# ---------------------------------------------------------------- icons
def _render_icon(size):
    """One canonical icon — neon orb on transparent background."""
    import pygame
    pygame.init()
    pygame.display.set_mode((1, 1), pygame.HIDDEN)
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    c = size / 2
    # 3 concentric glow rings
    for i, alpha in [(size * 0.45, 40), (size * 0.35, 80), (size * 0.25, 160)]:
        s = pygame.Surface((size, size), pygame.SRCALPHA)
        pygame.draw.circle(s, (0, 255, 200, alpha), (int(c), int(c)), int(i), 3)
        surf.blit(s, (0, 0))
    # core
    pygame.draw.circle(surf, (0, 255, 200), (int(c), int(c)), int(size * 0.18))
    pygame.draw.circle(surf, (235, 255, 250), (int(c), int(c)), int(size * 0.08))
    return surf


def build_icons():
    """Create icon.png, icon.ico, icon.icns as appropriate for this OS."""
    ICON_DIR.mkdir(exist_ok=True)
    import pygame
    pygame.init()
    pygame.display.set_mode((1, 1), pygame.HIDDEN)

    master_png = ICON_DIR / "icon_1024.png"
    pygame.image.save(_render_icon(1024), str(master_png))
    _ok(f"rendered {master_png.name}")

    system = platform.system()

    if system == "Windows":
        try:
            from PIL import Image
            img = Image.open(master_png)
            ico = ICON_DIR / "icon.ico"
            img.save(ico, sizes=[(16, 16), (32, 32), (48, 48),
                                 (64, 64), (128, 128), (256, 256)])
            _ok(f"generated {ico.name}")
            return str(ico)
        except ImportError:
            _warn("Pillow not installed — skipping .ico (pip install pillow)")
            return None

    elif system == "Darwin":
        iconset = ICON_DIR / "icon.iconset"
        if iconset.exists():
            shutil.rmtree(iconset)
        iconset.mkdir()
        from PIL import Image
        img = Image.open(master_png)
        for s in (16, 32, 64, 128, 256, 512, 1024):
            img.resize((s, s), Image.LANCZOS).save(iconset / f"icon_{s}x{s}.png")
            if s <= 512:
                img.resize((s * 2, s * 2), Image.LANCZOS).save(
                    iconset / f"icon_{s}x{s}@2x.png")
        icns = ICON_DIR / "icon.icns"
        r = subprocess.run(["iconutil", "-c", "icns", str(iconset),
                            "-o", str(icns)], capture_output=True)
        if r.returncode == 0:
            _ok(f"generated {icns.name}")
            return str(icns)
        _warn(f"iconutil failed: {r.stderr.decode()[:200]}")
        return None

    else:  # Linux
        png = ICON_DIR / "icon.png"
        shutil.copy2(master_png, png)
        _ok(f"generated {png.name}")
        return str(png)


# ---------------------------------------------------------------- debug gate
def run_debug_gate():
    _head("Running debug.py all")
    r = subprocess.run([sys.executable, "debug.py", "all"], cwd=HERE)
    if r.returncode != 0:
        _err("debug.py all failed — fix before shipping")
        sys.exit(1)
    _ok("debug gate passed")


# ---------------------------------------------------------------- pyinstaller
def build_with_pyinstaller(icon_path):
    _head("PyInstaller build")
    system = platform.system()

    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--name", APP_NAME,
    ]

    if system == "Darwin":
        args += ["--windowed", "--onefile"]
        if icon_path:
            args += ["--icon", icon_path]
        # macOS: hide console, set bundle identifier
        args += ["--osx-bundle-identifier", "com.yourname.neondodge"]

    elif system == "Windows":
        args += ["--onefile", "--windowed"]
        if icon_path:
            args += ["--icon", icon_path]

    else:  # Linux
        args += ["--onefile"]  # no console hide on Linux; that's fine for a game

    args.append(ENTRY)

    _info(" ".join(str(a) for a in args))
    r = subprocess.run(args, cwd=HERE)
    if r.returncode != 0:
        _err("PyInstaller failed")
        sys.exit(1)
    _ok("PyInstaller succeeded")


# ---------------------------------------------------------------- packaging
def _readme_text():
    system = platform.system()
    if system == "Darwin":
        run = "Double-click NeonDodge.app. If macOS blocks it, right-click and choose Open."
    elif system == "Windows":
        run = "Double-click NeonDodge.exe. If SmartScreen warns, click 'More info' then 'Run anyway'."
    else:
        run = "Make executable: chmod +x NeonDodge    Then run: ./NeonDodge"
    return f"""NEON DODGE
==========

{run}

Controls:
  Move      Mouse  or  WASD / Arrow keys
  Dash      Left click  (while heat < 100%)
  Attract   Right click
  Overcharge Left click  (when heat = 100%)
  Pause     P
  Mute      M
  Fullscreen F or F11
  Quit      Esc

Your save lives in a per-user data folder:
  Linux:   ~/.local/share/NeonDodge/neon_dodge_save.json
  macOS:   ~/Library/Application Support/NeonDodge/neon_dodge_save.json
  Windows: %APPDATA%\\NeonDodge\\neon_dodge_save.json

Delete that file to reset all progress.

Made with Python + Pygame. Have fun.
"""


def package():
    _head("Packaging")
    system = platform.system()
    dist = HERE / "dist"

    if system == "Darwin":
        app = dist / f"{APP_NAME}.app"
        if not app.exists():
            _err(f"expected {app} — PyInstaller output not found")
            sys.exit(1)
        out = HERE / f"{APP_NAME}-macos.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _, files in os.walk(app):
                for f in files:
                    p = Path(root) / f
                    z.write(p, p.relative_to(dist))
            z.writestr("README.txt", _readme_text())
        _ok(f"{out.name}  ({out.stat().st_size / 1e6:.1f} MB)")

    elif system == "Windows":
        exe = dist / f"{APP_NAME}.exe"
        if not exe.exists():
            _err(f"expected {exe} — PyInstaller output not found")
            sys.exit(1)
        out = HERE / f"{APP_NAME}-windows.zip"
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(exe, exe.name)
            z.writestr("README.txt", _readme_text())
        _ok(f"{out.name}  ({out.stat().st_size / 1e6:.1f} MB)")

    else:  # Linux
        binary = dist / APP_NAME
        if not binary.exists():
            _err(f"expected {binary} — PyInstaller output not found")
            sys.exit(1)
        binary.chmod(0o755)
        out = HERE / f"{APP_NAME}-linux.tar.gz"
        with tarfile.open(out, "w:gz") as t:
            t.add(binary, arcname=APP_NAME)
            # README alongside
            rp = HERE / "_README_for_package.txt"
            rp.write_text(_readme_text())
            t.add(rp, arcname="README.txt")
            rp.unlink()
        _ok(f"{out.name}  ({out.stat().st_size / 1e6:.1f} MB)")


# ---------------------------------------------------------------- main
def main(argv):
    quick = "--quick" in argv
    clean = "--clean" in argv

    _head(f"Shipper — {platform.system()} {platform.machine()}")
    _info(f"Python {sys.version.split()[0]}")

    if clean:
        for p in (HERE / "build", HERE / "dist", HERE / "build_icons"):
            if p.exists():
                shutil.rmtree(p)
                _ok(f"removed {p.name}/")
        for spec in HERE.glob("*.spec"):
            spec.unlink()
            _ok(f"removed {spec.name}")

    if not quick:
        run_debug_gate()
    else:
        _warn("--quick: skipping debug gate")

    icon = build_icons()
    build_with_pyinstaller(icon)
    package()

    _head("Done")
    system = platform.system()
    ext = {"Darwin": "zip", "Windows": "zip", "Linux": "tar.gz"}[system]
    print(f"  → dist/{APP_NAME}*      (raw build)")
    print(f"  → {APP_NAME}-{system.lower()}.{ext}   (ready to upload)")
    print()
    print("  Windows / Linux only? Use GitHub Actions for all three:")
    print("    git tag v1.0 && git push --tags")


if __name__ == "__main__":
    main(sys.argv[1:])