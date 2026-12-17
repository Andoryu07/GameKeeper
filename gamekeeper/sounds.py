"""Unlock sounds, generated on the fly so no audio files have to ship with the app.

Styles:
* "trophy"  - a soft rising pop, then a shimmering bell chord with a short echo tail
* "retro"   - a quick, bright 8-bit style two-note ding
* "classic" - the original two-note chime

Each style is written once to data/sounds/<style>-v<version>.wav.
"""
from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

from .storage import DATA_DIR

RATE = 44100
SOUNDS_DIR = DATA_DIR / "sounds"
STYLES = {"trophy": "Trophy (soft bell)", "retro": "Retro (8-bit ding)", "classic": "Classic chime"}
VERSION = 2          # bump when a sound changes, so the new one is generated


def _env(t: float, attack: float, decay: float) -> float:
    """Quick fade-in, then an exponential fade-out."""
    if t < 0:
        return 0.0
    return min(t / attack, 1.0) * math.exp(-t * decay)


def _bell(t: float, freq: float, decay: float = 5.0) -> float:
    """A bell-like tone: a few slightly inharmonic overtones that die away faster than the base."""
    v = 0.0
    for ratio, amp, d in ((1.0, 1.0, 1.0), (2.0, 0.45, 1.6), (2.76, 0.22, 2.2), (5.4, 0.12, 3.5), (8.93, 0.05, 5)):
        v += amp * math.exp(-t * decay * d) * math.sin(2 * math.pi * freq * ratio * t)
    return v


def _square(t: float, freq: float, harmonics: int = 7) -> float:
    """A softened square wave (odd harmonics only, so it isn't harsh)."""
    return sum(math.sin(2 * math.pi * freq * k * t) / k for k in range(1, 2 * harmonics, 2)) * 0.8


def _trophy(n: int) -> list[float]:
    out = [0.0] * n
    rnd = random.Random(7)
    for i in range(n):
        t = i / RATE
        v = 0.0
        # 1) soft rising pop: a short sine gliding up an octave
        if t < 0.12:
            f = 520 * (2 ** (t / 0.12))
            v += 0.35 * _env(t, 0.004, 28) * math.sin(2 * math.pi * f * t)
        # 2) the bell chord, notes landing one after another
        for start, freq, gain in ((0.07, 1046.5, 0.55), (0.10, 1568.0, 0.42), (0.13, 2093.0, 0.30)):
            lt = t - start
            if lt >= 0:
                v += gain * min(lt / 0.003, 1.0) * _bell(lt, freq, 3.2)
        # 3) a little sparkle on top
        lt = t - 0.13
        if 0 <= lt < 0.6:
            v += 0.05 * math.exp(-lt * 7) * (rnd.random() * 2 - 1) * math.sin(2 * math.pi * 6000 * t)
        out[i] = v
    return _echo(out, ((0.083, 0.32), (0.131, 0.22), (0.197, 0.14)))


def _retro(n: int) -> list[float]:
    out = [0.0] * n
    for i in range(n):
        t = i / RATE
        v = 0.0
        for start, freq, length in ((0.0, 987.8, 0.075), (0.075, 1318.5, 0.38)):
            lt = t - start
            if 0 <= lt < length:
                v += _env(lt, 0.002, 9 if start else 2) * _square(lt, freq)
        out[i] = 0.5 * v
    return _echo(out, ((0.11, 0.18),))


def _classic(n: int) -> list[float]:
    out = [0.0] * n
    for i in range(n):
        t = i / RATE
        v = 0.0
        for freq, start, length in ((880.0, 0.0, 0.35), (1318.5, 0.09, 0.5)):
            if start <= t < start + length:
                lt = t - start
                env = min(lt / 0.01, 1.0) * math.exp(-lt * 7)
                v += env * (math.sin(2 * math.pi * freq * t) + 0.3 * math.sin(4 * math.pi * freq * t))
        out[i] = v
    return out


def _echo(samples: list[float], taps) -> list[float]:
    """A few soft echoes, so the sound has a little room around it."""
    out = list(samples)
    for delay, gain in taps:
        d = int(delay * RATE)
        for i in range(d, len(out)):
            out[i] += samples[i - d] * gain
    return out


LENGTHS = {"trophy": 1.4, "retro": 0.7, "classic": 0.6}
MAKERS = {"trophy": _trophy, "retro": _retro, "classic": _classic}


def render(style: str) -> list[float]:
    style = style if style in MAKERS else "trophy"
    samples = MAKERS[style](int(RATE * LENGTHS[style]))
    peak = max(abs(s) for s in samples) or 1.0
    gain = 0.7 / peak
    fade = int(RATE * 0.05)                  # no click at the very end
    for i in range(fade):
        samples[-1 - i] *= i / fade
    return [s * gain for s in samples]


def sound_file(style: str) -> Path:
    """The WAV for a style, generated the first time it's needed."""
    style = style if style in MAKERS else "trophy"
    path = SOUNDS_DIR / f"{style}-v{VERSION}.wav"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        data = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32767)) for s in render(style))
        tmp = path.with_suffix(".tmp")
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(data)
        tmp.replace(path)
    return path
