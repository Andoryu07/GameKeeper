"""Unlock sounds, generated on the fly so no audio files have to ship with the app.

Styles (all quiet and soft-edged, like console unlock sounds):
* "trophy"  - soft chime: a warm major chord that swells in and fades away
* "retro"   - retro blip: two quick, rounded notes an octave apart
* "classic" - the original two-note chime
* "custom"  - your own sound file (see custom_file), copied into data/sounds

Each built-in style is written once to data/sounds/<style>-v<version>.wav.
"""
from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

from .storage import DATA_DIR

RATE = 44100
SOUNDS_DIR = DATA_DIR / "sounds"
STYLES = {"trophy": "Soft chime", "retro": "Retro blip", "classic": "Classic chime"}
VERSION = 3          # bump when a sound changes, so the new one is generated
PEAK = 0.3           # quiet: console unlock sounds peak around a quarter of full scale
AUDIO_FILES = "Sounds (*.wav *.mp3 *.m4a *.ogg *.flac *.aac)"


def _env(t: float, attack: float, decay: float) -> float:
    """Quick fade-in, then an exponential fade-out."""
    if t < 0:
        return 0.0
    return min(t / attack, 1.0) * math.exp(-t * decay)


def _tone(t: float, freq: float, detune: float = 0.0) -> float:
    """A warm tone: a sine with a little second harmonic, optionally doubled slightly out of tune."""
    v = math.sin(2 * math.pi * freq * t) + 0.15 * math.sin(4 * math.pi * freq * t)
    if detune:
        v = 0.5 * v + 0.5 * math.sin(2 * math.pi * (freq + detune) * t)
    return v


def _trophy(n: int) -> list[float]:
    out = [0.0] * n
    # C major, rising one note after another, each swelling in softly
    notes = ((0.00, 523.25, 0.55), (0.05, 783.99, 0.45), (0.10, 1046.5, 0.38), (0.16, 2093.0, 0.10))
    for i in range(n):
        t = i / RATE
        v = 0.0
        for start, freq, gain in notes:
            lt = t - start
            if lt > 0:
                swell = min(lt / 0.09, 1.0) ** 2          # soft attack, no click or "ping"
                v += gain * swell * math.exp(-lt * 2.6) * _tone(lt, freq, 1.2)
        out[i] = v
    return _echo(out, ((0.09, 0.18), (0.17, 0.09)))


def _retro(n: int) -> list[float]:
    out = [0.0] * n
    for i in range(n):
        t = i / RATE
        v = 0.0
        for start, freq, length, decay in ((0.0, 523.25, 0.09, 14), (0.07, 1046.5, 0.45, 7)):
            lt = t - start
            if 0 <= lt < length:
                # rounded (sine + a touch of the third harmonic), not a harsh square
                v += _env(lt, 0.006, decay) * (math.sin(2 * math.pi * freq * lt) + 0.12 * math.sin(6 * math.pi * freq * lt))
        out[i] = v
    return _echo(out, ((0.08, 0.12),))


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


LENGTHS = {"trophy": 1.35, "retro": 0.6, "classic": 0.6}
MAKERS = {"trophy": _trophy, "retro": _retro, "classic": _classic}


def render(style: str) -> list[float]:
    style = style if style in MAKERS else "trophy"
    samples = MAKERS[style](int(RATE * LENGTHS[style]))
    peak = max(abs(s) for s in samples) or 1.0
    gain = PEAK / peak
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


def custom_file() -> Path | None:
    """The sound file you chose, if there is one."""
    found = sorted(SOUNDS_DIR.glob("custom.*")) if SOUNDS_DIR.exists() else []
    return found[0] if found else None


def set_custom_file(src: str | Path) -> Path:
    """Copy a sound file into data/sounds as your custom unlock sound."""
    import shutil
    SOUNDS_DIR.mkdir(parents=True, exist_ok=True)
    for old in SOUNDS_DIR.glob("custom.*"):
        old.unlink(missing_ok=True)
    dest = SOUNDS_DIR / ("custom" + (Path(src).suffix.lower() or ".wav"))
    shutil.copyfile(src, dest)
    return dest


def file_for(style: str) -> Path | None:
    """The file to play for a style ("custom" falls back to the soft chime if its file is gone)."""
    if style == "custom":
        return custom_file() or sound_file("trophy")
    return sound_file(style)
