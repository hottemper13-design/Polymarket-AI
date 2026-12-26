# =============================================================================
#  sounds.py  -  the app's own alert sounds: low plucked strings with a wooden thump (baritone guitar)
# -----------------------------------------------------------------------------
#  Made here with plain math, so there are no sound files to ship. They are written
#  to <data folder>/sounds the first time, and again when the volume changes.
# =============================================================================
import array
import math
import os
import random
import subprocess
import sys
import threading
import wave

RATE = 44100
C2, D2, F2, G2, A2, C3, D3, F3, G3, A3, C4, D4 = (65.41, 73.42, 87.31, 98.0, 110.0, 130.81, 146.83, 174.61, 196.0, 220.0,
                                                    261.63, 293.66)

# name: (loudness, [(start sec, note, strength)], [(start sec, thump strength)])
TUNES = {
    "headsup": (0.70, [(0.00, G2, .9), (0.22, D3, .9)], [(0.00, .6), (0.22, .6)]),                     # two low knocks
    "up": (1.00, [(0.00, G2, 1.0), (0.17, D3, .9), (0.34, G3, 1.0), (0.34, G2, .7), (0.36, D3, .6)],
           [(0.00, .8), (0.34, 1.0)]),                                                                # climbs to a power chord
    "down": (1.00, [(0.00, G3, .9), (0.17, D3, .9), (0.34, G2, 1.0), (0.35, D2, .8)],
             [(0.00, .7), (0.34, 1.0)]),                                                              # walks down
    "win": (1.00, [(0.00, C3, .9), (0.13, C3, .8), (0.26, G3, .9), (0.44, C4, 1.0), (0.45, G3, .8), (0.46, C3, .9), (0.46, C2, .8)],
            [(0.00, .7), (0.13, .5), (0.26, .6), (0.44, 1.0)]),                                       # big open chord
    "loss": (0.75, [(0.00, D3, .8), (0.30, A2, .9), (0.31, D2, .7)], [(0.30, .5)]),                    # low and short
    "exit": (1.00, [(0.00, A2, 1.0), (0.01, A3, .8), (0.18, A2, 1.0), (0.19, A3, .8),
                    (0.62, A2, 1.0), (0.63, A3, .8), (0.80, A2, 1.0), (0.81, A3, .8)],
             [(0.00, 1.0), (0.18, 1.0), (0.62, 1.0), (0.80, 1.0)]),                                   # firm double knock, twice
}
folder, volume = "", 70
_lock = threading.Lock()


def pluck(f: float, sec: float, rng: random.Random) -> list:
    """A plucked string: its bent shape runs round a loop and slowly loses its brightness."""
    size = RATE / f - 0.5
    n = int(size)
    frac = size - n
    loop, low, at = [], 0.0, .31 * (n + 1)
    for i in range(n + 1):                                 # string pulled aside by a thumb, with a little finger noise
        low += .12 * (rng.uniform(-1, 1) - low)
        loop.append((i / at if i < at else (n + 1 - i) / (n + 1 - at)) + .22 * low)
    mean = sum(loop) / len(loop)
    loop = [x - mean for x in loop]
    top = max(map(abs, loop)) or 1.0
    loss = .001 ** (1 / (f * 2.0))                         # rings for about two seconds
    out, m, last = [], n + 1, 0.0
    for i in range(int(sec * RATE)):
        x = loop[i % m]
        y = loop[(i + 1) % m]
        z = x + (1 - frac) * (y - x)                       # fine tuning between two samples
        loop[i % m] = loss * .5 * (z + last)
        last = z
        out.append(x / top)
    return out


def render(name: str, vol: int) -> array.array:
    loud, notes, thumps = TUNES[name]
    rng = random.Random(7)
    n = int(RATE * (max(t for t, _, _ in notes) + 1.7))
    buf = [0.0] * n
    for start, f, amp in notes:
        s0 = int(start * RATE)
        for i, x in enumerate(pluck(f, (n - s0) / RATE, rng)):
            buf[min(n - 1, s0 + i)] += amp * x * (i / 90 if i < 90 else 1.0)
    for start, amp in thumps:                              # a fist on a wooden table
        s0, ph = int(start * RATE), 0.0
        for i in range(min(n - s0, int(.28 * RATE))):
            t = i / RATE
            ph += 2 * math.pi * (62 + 85 * math.exp(-t / .018)) / RATE
            buf[s0 + i] += amp * (.95 * math.sin(ph) * math.exp(-t / .055)
                                  + .30 * math.sin(2 * math.pi * 235 * t) * math.exp(-t / .016)) * min(1.0, i / 60)
    for delay, gain in ((.037, .14), (.061, .10), (.097, .07)):          # a small room
        d, low = int(delay * RATE), 0.0
        for i in range(d, n):
            low += .2 * (buf[i - d] - low)
            buf[i] += gain * low
    low = 0.0
    for i, x in enumerate(buf):                            # lift the body of the string, for speakers with no deep bass
        low += .050 * (x - low)
        buf[i] = .8 * low + 3.0 * (x - low)
    peak = max(1e-9, max(map(abs, buf)))
    buf = [math.tanh(1.9 * x / peak) for x in buf]         # a little tube warmth, so small speakers carry it
    fade = int(.4 * RATE)
    g = 32767 * .85 * loud * (max(0, min(100, vol)) / 100) ** 1.5
    return array.array("h", (int(x * g * min(1.0, (n - i) / fade)) for i, x in enumerate(buf)))


def path(name: str) -> str:
    return os.path.join(folder, f"{name}_low_{volume}.wav")


def make_all() -> None:
    """Write any missing files (about a second of work, so call it on a thread)."""
    with _lock:
        os.makedirs(folder, exist_ok=True)
        for f in os.listdir(folder):
            if f.endswith(".wav") and not f.endswith(f"_low_{volume}.wav"):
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
