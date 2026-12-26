# =============================================================================
#  sounds.py  -  the app's own alert sounds: soft wooden chimes (marimba-like)
# -----------------------------------------------------------------------------
#  Made here with plain math, so there are no sound files to ship. They are written
#  to <data folder>/sounds the first time, and again when the volume changes.
# =============================================================================
import array
import math
import os
import subprocess
import sys
import threading
import wave

RATE = 44100
C4, F4, G4, A4, C5, D5, E5, G5, A5, C6, E6 = (261.63, 349.23, 392.0, 440.0, 523.25, 587.33, 659.26, 783.99, 880.0, 1046.5, 1318.5)

# name: (loudness, [(start sec, note, strength)])
TUNES = {
    "headsup": (0.55, [(0.00, G4, .8), (0.20, C5, .9)]),                                    # a gentle knock
    "up": (0.90, [(0.00, C5, .8), (0.14, E5, .9), (0.28, G5, 1.0), (0.28, C5, .4)]),        # climbs
    "down": (0.90, [(0.00, G5, .9), (0.14, E5, .9), (0.28, C5, 1.0), (0.28, C4, .5)]),      # steps down
    "win": (0.90, [(0.00, G4, .7), (0.11, C5, .8), (0.22, E5, .9), (0.33, G5, .9),
                   (0.48, C6, 1.0), (0.48, E5, .5), (0.48, C5, .5)]),                       # little fanfare
    "loss": (0.60, [(0.00, A4, .8), (0.24, F4, .9), (0.24, C4, .4)]),                       # soft and low
    "exit": (0.95, [(0.00, A5, 1.0), (0.15, A5, .9), (0.55, A5, 1.0), (0.70, A5, .9)]),     # wants attention
}
folder, volume = "", 70
_lock = threading.Lock()


def render(name: str, vol: int) -> array.array:
    loud, notes = TUNES[name]
    n = int(RATE * (max(t for t, _, _ in notes) + 1.5))
    buf = [0.0] * n
    for start, f, amp in notes:
        s0 = int(start * RATE)
        # a wooden bar: strong base note, a quick knock two octaves up, a touch of warmth below
        for ratio, a, decay in ((1.0, 1.0, .42), (4.0, .20, .09), (2.0, .10, .20), (0.5, .14, .30)):
            w = 2 * math.pi * f * ratio / RATE
            k = math.exp(-1.0 / (decay * RATE))
            env = a * amp
            for i in range(min(n - s0, int(decay * RATE * 7))):
                buf[s0 + i] += env * math.sin(w * i) * (i / 220 if i < 220 else 1.0)       # 5 ms soft attack
                env *= k
    for delay, gain in ((.043, .16), (.071, .12), (.113, .08)):                             # a small, warm room
        d = int(delay * RATE)
        low = 0.0
        for i in range(d, n):
            low += .25 * (buf[i - d] - low)
            buf[i] += gain * low
    fade = int(.15 * RATE)
    peak = max(1e-9, max(map(abs, buf)))
    g = 32767 * .8 * loud * (max(0, min(100, vol)) / 100) ** 1.5 / peak
    return array.array("h", (int(x * g * min(1.0, (n - i) / fade)) for i, x in enumerate(buf)))


def path(name: str) -> str:
    return os.path.join(folder, f"{name}_{volume}.wav")


def make_all() -> None:
    """Write any missing files (about a second of work, so call it on a thread)."""
    with _lock:
        os.makedirs(folder, exist_ok=True)
        for f in os.listdir(folder):
            if f.endswith(".wav") and not f.endswith(f"_{volume}.wav"):
                try:
                    os.remove(os.path.join(folder, f))
                except OSError:
                    pass
        for name in TUNES:
            p = path(name)
            if os.path.exists(p):
                continue
            data = render(name, volume)
            if sys.byteorder == "big":
                data.byteswap()
            with wave.open(p + ".part", "wb") as w:
                w.setnchannels(1)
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
