# =============================================================================
#  sounds.py  -  plays the app's own alert sounds
# -----------------------------------------------------------------------------
#  The sounds are composed by tools/make_sounds.py and shipped in sound_data.py. They are
#  unpacked to <data folder>/sounds at the chosen volume the first time, and again when the
#  sounds or the volume change.
# =============================================================================
import array
import base64
import lzma
import os
import subprocess
import sys
import threading
import wave
import zlib
from itertools import accumulate

import sound_data

RATE = 44100
folder, volume = "", 70
_lock = threading.Lock()


def _undo(step: array.array) -> list:
    """Steps between steps -> samples (16-bit, wrapping)."""
    return [((x + 32768) & 65535) - 32768 for x in accumulate(accumulate(step))]


def render(name: str, vol: int) -> array.array:
    """Stereo samples, left and right in turn, at the given volume."""
    raw = lzma.decompress(base64.b64decode(sound_data.DATA[name]))
    half = len(raw) // 2
    both = bytearray(len(raw))
    both[0::2], both[1::2] = raw[:half], raw[half:]
    steps = array.array("h")
    steps.frombytes(bytes(both))
    if sys.byteorder == "big":
        steps.byteswap()
    n = len(steps) // 2
    left, diff = _undo(steps[:n]), _undo(steps[n:])
    g = (max(0, min(100, vol)) / 100) ** 1.5
    out = array.array("h", bytes(4 * n))
    out[0::2] = array.array("h", (int(x * g) for x in left))
    out[1::2] = array.array("h", (int((((a + b + 32768) & 65535) - 32768) * g) for a, b in zip(left, diff)))
    return out


def _tag() -> str:
    """Changes with the sounds, so an update never leaves an old one behind."""
    return f"_{zlib.crc32(''.join(sound_data.DATA[k][:400] for k in sorted(sound_data.DATA)).encode()):08x}_{volume}.wav"


def path(name: str) -> str:
    return os.path.join(folder, name + _tag())


def make_all() -> None:
    """Write any missing files (about a second of work, so call it on a thread)."""
    with _lock:
        os.makedirs(folder, exist_ok=True)
        keep = _tag()
        for f in os.listdir(folder):
            if f.endswith((".wav", ".part")) and not f.endswith(keep):
                try:
                    os.remove(os.path.join(folder, f))
                except OSError:
                    pass
        for name in sound_data.DATA:
            p = path(name)
            if os.path.exists(p):
                continue
            data = render(name, volume)
            if sys.byteorder == "big":
                data.byteswap()
            with wave.open(p + ".part", "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(data.tobytes())
            os.replace(p + ".part", p)


def setup(data_dir: str, vol: int) -> None:
    global folder, volume
    folder, volume = os.path.join(data_dir, "sounds"), int(vol)
    threading.Thread(target=make_all, name="sounds", daemon=True).start()


def for_alert(kind: str, title: str) -> str:
    words = title.upper().replace(":", " ").split()
    if kind in ("result", "result5m"):
        return "win" if "WIN" in words else "loss"
    if kind == "exit":
        return "exit"
    if kind == "headsup":
        return "headsup"
    return "down" if "DOWN" in words else "up"


def play(name: str) -> bool:
    """Play without waiting. False if it couldn't (the caller then uses the system sound)."""
    p = path(name)
    if volume <= 0:
        return True
    if not os.path.exists(p):
        return False
    try:
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(p, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        elif sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/afplay", p], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            return False
        return True
    except Exception:  # noqa: BLE001
        return False


def stop() -> None:
    """Cut off a sound that is playing now."""
    if sys.platform == "win32":
        import winsound
        try:
            winsound.PlaySound(None, winsound.SND_PURGE)
        except RuntimeError:
            pass
