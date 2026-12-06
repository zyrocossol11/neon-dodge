"""
audio.py — procedural synthwave music + full SFX kit.

Design:
  * No audio assets on disk. Everything is synthesized at startup using numpy.
  * 3 gameplay tracks + 1 menu track, queued end-to-end on channel 0 so the
    player hears continuous variation and never an obvious loop point.
  * Channel 0 is reserved so SFX can never steal it. Channels 1-7 handle SFX.
  * Graceful degradation: if numpy or the mixer is unavailable, all functions
    become no-ops. The game still runs.
  * Runtime volume: master * music for music, master * sfx for SFX. Wired to
    save["settings"] via apply_settings(); expose setters for the settings menu.

Public API
----------
    init_audio()                         -> bool (True if mixer ready)
    shutdown_audio()

    play_menu_music()
    play_gameplay_music()
    pause_music()
    resume_music()
    stop_music()

    play_sfx(name)                       -> None (safe if missing)
    tick_music()                         -> call once per frame

    apply_settings(settings_dict)        -> from save["settings"]
    set_master_volume(v) / set_music_volume(v) / set_sfx_volume(v)
    toggle_muted() -> bool (new muted state)
    is_muted() -> bool

    MUSIC_TRACKS / MUSIC_MENU names for debugging
"""

import pygame
import numpy as np  # hard-required for audio; imported by main.py inside try/except

from config import (
    AUDIO_SAMPLE_RATE as SR,
    AUDIO_CHANNELS,
    AUDIO_RESERVED,
)


# ============================================================ state
_MUSIC_VOLUME = 0.55
_SFX_VOLUME   = 0.90
_MASTER_VOL   = 1.00
_MUTED        = False

_ready = False
_music_channel = None
_sfx_channels = []  # preallocated for speed

# Public for debugging
MUSIC_TRACKS = []   # list of pygame.Sound, gameplay
MUSIC_MENU   = None
SFX = {}            # name -> pygame.Sound


# ============================================================ synth primitives
def _note(freq, dur, wave='square', vol=0.3,
          attack=0.005, release=0.05, sr=SR):
    """A single enveloped note."""
    n = int(sr * dur)
    if n < 2:
        return np.zeros(2)
    t = np.linspace(0, dur, n, False)
    phase = 2 * np.pi * freq * t
    if wave == 'square':
        s = np.sign(np.sin(phase))
    elif wave == 'saw':
        s = 2 * (t * freq - np.floor(t * freq + 0.5))
    elif wave == 'sine':
        s = np.sin(phase)
    elif wave == 'triangle':
        s = 2 * np.abs(2 * (t * freq - np.floor(t * freq + 0.5))) - 1
    elif wave == 'noise':
        s = np.random.uniform(-1, 1, n)
    else:
        s = np.sin(phase)
    a = min(int(attack * sr), n // 4)
    r = min(int(release * sr), n // 3)
    env = np.ones(n)
    if a > 0:
        env[:a] = np.linspace(0, 1, a)
    if r > 0:
        env[-r:] = np.linspace(1, 0, r)
    return s * env * vol


def _sweep(f1, f2, dur, wave='saw', vol=0.25, decay=6.0, sr=SR):
    """Frequency sweep from f1 to f2 over dur seconds, exponential decay."""
    n = int(sr * dur)
    if n < 2:
        return np.zeros(2)
    t = np.linspace(0, dur, n, False)
    freq = f1 + (f2 - f1) * (t / dur)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    if wave == 'saw':
        s = 2 * ((phase / (2 * np.pi)) % 1) - 1
    elif wave == 'square':
        s = np.sign(np.sin(phase))
    elif wave == 'triangle':
        s = 2 * np.abs(2 * ((phase / (2 * np.pi)) % 1) - 1) - 1
    else:
        s = np.sin(phase)
    return s * np.exp(-t * decay) * vol


def _kick(sr=SR, dur=0.16):
    n = int(sr * dur)
    t = np.linspace(0, dur, n, False)
    freq = 50 + 110 * np.exp(-t * 45)
    return np.sin(2 * np.pi * freq * t) * np.exp(-t * 9) * 0.55


def _snare(sr=SR, dur=0.12):
    n = int(sr * dur)
    t = np.linspace(0, dur, n, False)
    noise = np.random.uniform(-1, 1, n) * np.exp(-t * 22) * 0.28
    body = np.sin(2 * np.pi * 180 * t) * np.exp(-t * 30) * 0.18
    return noise + body


def _hat(sr=SR, dur=0.045):
    n = int(sr * dur)
    t = np.linspace(0, dur, n, False)
    return np.random.uniform(-1, 1, n) * np.exp(-t * 65) * 0.16


def _to_sound(mono):
    """Turn a mono float array into a stereo pygame.Sound."""
    if not _ready:
        return None
    stereo = np.column_stack([mono, mono])
    audio = (stereo * 32767).astype(np.int16)
    return pygame.sndarray.make_sound(np.ascontiguousarray(audio))


def _seq(notes, wave='square', vol=0.28):
    parts = [_note(f, d, wave, vol) for f, d in notes]
    return _to_sound(np.concatenate(parts))


# ============================================================ music track builder
def _build_track(progression, bpm=128, bars_per_chord=2,
                 arp_steps=16, drums='full'):
    """Assemble a full looping section. Peak-normalized, click-free ends."""
    beat = 60.0 / bpm
    bar = beat * 4
    num_bars = len(progression) * bars_per_chord
    n = int(bar * num_bars * SR)
    mix = np.zeros(n)

    def place(sig, t0):
        s = int(t0 * SR)
        if s >= n:
            return
        e = min(n, s + len(sig))
        mix[s:e] += sig[:e - s]

    # --- bass (syncopated pattern, root of each chord, one octave down)
    for ci, ch in enumerate(progression):
        root = ch[0] / 2
        for b in range(bars_per_chord):
            base_t = (ci * bars_per_chord + b) * bar
            for step, amp in [(0, 1.0), (1.5, 0.65), (2, 0.9),
                              (3.5, 0.65), (4, 1.0), (5.5, 0.65)]:
                place(_note(root, beat * 0.42, 'saw', 0.14 * amp),
                      base_t + step * beat / 2)

    # --- pad (sustained chord)
    for ci, ch in enumerate(progression):
        for b in range(bars_per_chord):
            t = (ci * bars_per_chord + b) * bar
            for f in ch:
                place(_note(f * 2, bar * 0.94, 'sine', 0.045,
                            attack=0.08, release=0.25), t)

    # --- arp (alternating up/down each bar for internal variety)
    for ci, ch in enumerate(progression):
        for b in range(bars_per_chord):
            base_t = (ci * bars_per_chord + b) * bar
            reverse = (b % 2 == 1)
            step_t = bar / arp_steps
            for s in range(arp_steps):
                idx = (len(ch) - 1) - (s % len(ch)) if reverse else (s % len(ch))
                f = ch[idx] * 2
                accent = 1.4 if s % 4 == 0 else 0.75
                place(_note(f, step_t * 0.65, 'square', 0.07 * accent),
                      base_t + s * step_t)

    # --- drums
    if drums == 'full':
        for ci in range(num_bars):
            t = ci * bar
            place(_kick(), t)
            place(_kick(), t + 2 * beat)
            place(_snare(), t + beat)
            place(_snare(), t + 3 * beat)
            for i in range(16):
                place(_hat() * (1.4 if i % 4 == 0 else 0.75), t + i * beat / 4)
    elif drums == 'energetic':
        for ci in range(num_bars):
            t = ci * bar
            place(_kick(), t)
            place(_kick(), t + 2 * beat)
            place(_kick(), t + 3 * beat)
            place(_snare(), t + beat)
            place(_snare(), t + 3.5 * beat)
            for i in range(16):
                place(_hat() * (1.5 if i % 2 == 0 else 0.85), t + i * beat / 4)
    elif drums == 'calm':
        for ci in range(num_bars):
            t = ci * bar
            if ci % 2 == 0:
                place(_kick(dur=0.12) * 0.65, t)
            for i in range(8):
                place(_hat() * 0.35, t + i * beat / 2)

    peak = np.abs(mix).max()
    if peak > 0:
        mix = mix / peak * 0.72
    fade = int(0.005 * SR)
    mix[:fade] *= np.linspace(0, 1, fade)
    mix[-fade:] *= np.linspace(1, 0, fade)
    return _to_sound(mix)


# ============================================================ chord palettes
_Am = [220.00, 261.63, 329.63]
_F  = [174.61, 220.00, 261.63]
_C  = [130.81, 164.81, 196.00]
_G  = [196.00, 246.94, 293.66]
_Dm = [146.83, 174.61, 220.00]
_Bb = [116.54, 146.83, 174.61]
_Cm = [130.81, 155.56, 196.00]
_Ab = [103.83, 130.81, 155.56]
_Eb = [155.56, 196.00, 233.08]


# ============================================================ sfx kit
def _build_sfx():
    """Populate module-level SFX dict with all game sounds."""
    if not _ready:
        return

    def put(name, sound):
        SFX[name] = sound

    # -- existing 2.1 SFX
    put('near',     _seq([(880, 0.03), (1320, 0.05)], 'square', 0.14))
    put('gem',      _seq([(523, 0.04), (659, 0.04), (784, 0.04), (1047, 0.09)],
                         'square', 0.22))
    put('shield',   _seq([(330, 0.06), (440, 0.06), (660, 0.10)], 'triangle', 0.28))
    put('mult',     _seq([(440, 0.05), (554, 0.05), (659, 0.05), (880, 0.10)],
                         'square', 0.24))
    put('slow',     _seq([(660, 0.06), (440, 0.06), (330, 0.10)], 'sine', 0.30))
    put('break',    _seq([(880, 0.04), (660, 0.04), (440, 0.08)], 'saw', 0.22))
    put('level',    _seq([(523, 0.05), (659, 0.05), (784, 0.05), (1047, 0.16)],
                         'triangle', 0.24))

    # death — descending tone + noise burst
    dur = 0.60
    n_ = int(dur * SR)
    t = np.linspace(0, dur, n_, False)
    freq = 440 * np.exp(-t * 4.5) + 60
    tone = np.sin(2 * np.pi * freq * t) * np.exp(-t * 3.5) * 0.45
    noise = np.random.uniform(-1, 1, n_) * np.exp(-t * 6) * 0.35
    put('death', _to_sound(tone + noise))

    # -- new 2.2 SFX
    # dash — quick descending zip
    put('dash', _to_sound(np.concatenate([
        _sweep(900, 400, 0.08, 'saw', 0.20),
        _sweep(400, 200, 0.05, 'saw', 0.12),
    ])))
    # dash ready — subtle rising tick
    put('dash_ready', _seq([(1200, 0.03), (1600, 0.05)], 'sine', 0.10))
    # attract — rising magnetic sweep
    put('attract', _sweep(300, 1200, 0.20, 'triangle', 0.22, decay=3.0))
    # overcharge — big charge-up then blast
    charge = _sweep(200, 1400, 0.35, 'saw', 0.20, decay=1.5)
    blast_dur = 0.35
    bn = int(blast_dur * SR)
    bt = np.linspace(0, blast_dur, bn, False)
    blast = (np.random.uniform(-1, 1, bn) * np.exp(-bt * 8) * 0.45
             + np.sin(2 * np.pi * (80 + 120 * np.exp(-bt * 12)) * bt)
             * np.exp(-bt * 5) * 0.35)
    put('overcharge', _to_sound(np.concatenate([charge, blast])))
    # coin pickup — short bright blip
    put('coin', _seq([(1760, 0.03), (2349, 0.05)], 'triangle', 0.15))
    # purchase — cash-register style ascending arp
    put('purchase', _seq([(784, 0.05), (1047, 0.05), (1319, 0.08)],
                         'square', 0.20))
    # achievement — bright 4-note fanfare
    put('achievement', _seq([(659, 0.06), (880, 0.06), (1319, 0.06), (1760, 0.18)],
                            'triangle', 0.22))
    # mission complete — softer chime
    put('mission_done', _seq([(523, 0.06), (784, 0.06), (1047, 0.12)],
                             'sine', 0.22))
    # ui click
    put('ui_click', _seq([(880, 0.02), (660, 0.03)], 'square', 0.14))
    # game start sting
    put('game_start', _seq([(392, 0.06), (523, 0.06), (784, 0.14)],
                           'triangle', 0.24))
    # laser warning beep
    put('warn', _seq([(600, 0.04), (600, 0.04)], 'square', 0.12))


# ============================================================ volume plumbing
def _music_gain():
    if _MUTED:
        return 0.0
    return _MASTER_VOL * _MUSIC_VOLUME


def _sfx_gain():
    if _MUTED:
        return 0.0
    return _MASTER_VOL * _SFX_VOLUME


def _apply_music_gain():
    if _music_channel:
        try:
            _music_channel.set_volume(_music_gain())
        except Exception:
            pass


def set_master_volume(v):
    global _MASTER_VOL
    _MASTER_VOL = max(0.0, min(1.0, float(v)))
    _apply_music_gain()


def set_music_volume(v):
    global _MUSIC_VOLUME
    _MUSIC_VOLUME = max(0.0, min(1.0, float(v)))
    _apply_music_gain()


def set_sfx_volume(v):
    global _SFX_VOLUME
    _SFX_VOLUME = max(0.0, min(1.0, float(v)))


def toggle_muted():
    global _MUTED
    _MUTED = not _MUTED
    _apply_music_gain()
    return _MUTED


def is_muted():
    return _MUTED


def apply_settings(settings):
    """Read a save['settings'] dict and apply volume + mute flags."""
    if not isinstance(settings, dict):
        return
    set_master_volume(settings.get('master_volume', _MASTER_VOL))
    set_music_volume(settings.get('music_volume', _MUSIC_VOLUME))
    set_sfx_volume(settings.get('sfx_volume', _SFX_VOLUME))
    global _MUTED
    _MUTED = bool(settings.get('muted', False))
    _apply_music_gain()


# ============================================================ sfx dispatch
def play_sfx(name):
    if not _ready or _MUTED or _SFX_VOLUME <= 0.0:
        return
    snd = SFX.get(name)
    if snd is None:
        return
    try:
        ch = pygame.mixer.find_channel(True)
        if ch is None:
            return
        if ch in _sfx_channels:
            ch.set_volume(_sfx_gain())
            ch.play(snd)
    except Exception:
        pass


# ============================================================ music manager
class _MusicManager:
    """Owns channel 0 and a playlist. Queues tracks end-to-end so the loop
    point is never obvious."""

    def __init__(self):
        self.channel = None
        self.playlist = []
        self.idx = 0
        self.current_name = ""

    def _ensure_channel(self):
        if self.channel is None:
            try:
                pygame.mixer.set_reserved(AUDIO_RESERVED)
                self.channel = pygame.mixer.Channel(0)
            except Exception:
                self.channel = None

    def set_playlist(self, tracks, name=""):
        if not _ready or self.channel is None:
            return
        tracks = [t for t in tracks if t is not None]
        self.playlist = tracks
        self.idx = 0
        self.current_name = name
        try:
            self.channel.stop()
        except Exception:
            pass
        if tracks:
            try:
                self.channel.set_volume(_music_gain())
                self.channel.play(tracks[0])
                self._queue_next()
            except Exception:
                pass

    def _queue_next(self):
        if not self.channel or not self.playlist:
            return
        if len(self.playlist) == 1:
            try:
                self.channel.queue(self.playlist[0])
            except Exception:
                pass
            return
        self.idx = (self.idx + 1) % len(self.playlist)
        try:
            self.channel.queue(self.playlist[self.idx])
        except Exception:
            pass

    def tick(self):
        if not self.channel:
            return
        try:
            busy = self.channel.get_busy()
            queued = self.channel.get_queue()
        except Exception:
            return
        if busy and queued is None:
            self._queue_next()

    def pause(self):
        if self.channel:
            try:
                self.channel.pause()
            except Exception:
                pass

    def resume(self):
        if self.channel:
            try:
                self.channel.unpause()
            except Exception:
                pass

    def stop(self):
        if self.channel:
            try:
                self.channel.stop()
            except Exception:
                pass


_music = _MusicManager()


def play_menu_music():
    if not _ready or MUSIC_MENU is None:
        return
    _music.set_playlist([MUSIC_MENU], name="menu")


def play_gameplay_music():
    if not _ready or not MUSIC_TRACKS:
        return
    _music.set_playlist(MUSIC_TRACKS, name="gameplay")


def pause_music():
    _music.pause()


def resume_music():
    _music.resume()


def stop_music():
    _music.stop()


def tick_music():
    _music.tick()


# ============================================================ init / shutdown
def init_audio():
    """Return True if the mixer is ready and at least SFX were built."""
    global _ready, MUSIC_TRACKS, MUSIC_MENU

    if pygame.mixer.get_init() is None:
        print("[audio] mixer unavailable — running silent")
        return False

    try:
        pygame.mixer.set_num_channels(16)
        pygame.mixer.set_reserved(AUDIO_RESERVED)
    except Exception:
        pass

    # Pre-warm SFX channels 1..7
    for i in range(1, 8):
        try:
            _sfx_channels.append(pygame.mixer.Channel(i))
        except Exception:
            pass

    _ready = True
    _music._ensure_channel()

    # Build music
    try:
        MUSIC_TRACKS = [
            _build_track([_Am, _F, _C, _G],   bpm=126, drums='full',      arp_steps=16),
            _build_track([_Dm, _Bb, _F, _C],  bpm=132, drums='full',      arp_steps=8),
            _build_track([_Cm, _Ab, _Eb, _Bb], bpm=140, drums='energetic', arp_steps=16),
        ]
        MUSIC_TRACKS = [t for t in MUSIC_TRACKS if t is not None]
        MUSIC_MENU = _build_track([_Am, _F, _C, _G],
                                  bpm=100, drums='calm',
                                  arp_steps=8, bars_per_chord=1)
    except Exception as e:
        print("[audio] music build failed:", e)
        MUSIC_TRACKS = []
        MUSIC_MENU = None

    # Build SFX
    try:
        _build_sfx()
    except Exception as e:
        print("[audio] sfx build failed:", e)

    return True


def shutdown_audio():
    global _ready
    _ready = False
    try:
        _music.stop()
    except Exception:
        pass
    try:
        pygame.mixer.stop()
    except Exception:
        pass


# ============================================================ self-test
if __name__ == "__main__":
    import os
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

    pygame.mixer.pre_init(SR, -16, AUDIO_CHANNELS, 512)
    pygame.init()
    pygame.display.set_mode((1, 1))

    print("Testing audio.py ...")
    ok = init_audio()
    if not ok:
        print("  ! mixer not available in this environment")
        raise SystemExit(0)

    assert MUSIC_MENU is not None, "menu track not built"
    assert len(MUSIC_TRACKS) == 3, f"expected 3 gameplay tracks, got {len(MUSIC_TRACKS)}"

    expected_sfx = {
        'near', 'gem', 'shield', 'mult', 'slow', 'break', 'level', 'death',
        'dash', 'dash_ready', 'attract', 'overcharge', 'coin', 'purchase',
        'achievement', 'mission_done', 'ui_click', 'game_start', 'warn',
    }
    missing = expected_sfx - set(SFX.keys())
    assert not missing, f"missing SFX: {missing}"

    # Volumes should compound; muting should zero everything
    set_master_volume(0.5); set_music_volume(0.8); set_sfx_volume(0.6)
    assert abs(_music_gain() - 0.4) < 1e-6, "music gain wrong"
    assert abs(_sfx_gain() - 0.3) < 1e-6, "sfx gain wrong"
    toggle_muted()
    assert _music_gain() == 0.0 and _sfx_gain() == 0.0, "mute didn't zero gain"
    toggle_muted()

    # play_sfx shouldn't raise with unknown name or in dummy driver
    play_sfx('this_does_not_exist')
    play_sfx('coin')
    play_sfx('dash')
    play_sfx('overcharge')

    # Music playlist queuing shouldn't raise
    play_menu_music()
    play_gameplay_music()
    pause_music(); resume_music(); stop_music()
    tick_music()

    apply_settings({'master_volume': 1.0, 'music_volume': 0.55,
                    'sfx_volume': 0.9, 'muted': False})

    shutdown_audio()
    print("  [OK] all assertions passed")
    print("Done.")
    pygame.quit()