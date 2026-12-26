"""Builds sound_data.py, the app's alert sounds. Run by hand (needs numpy) after changing a sound:
    python tools/make_sounds.py
Layers: electric piano, warm synth pad, plucked synth, deep bass, soft air, and a small hall around them."""
import base64
import lzma
import os
import textwrap
import wave

import numpy as np

SR = 44100
rng = np.random.default_rng(4)
NOTE = {n: i for i, n in enumerate("C C# D D# E F F# G G# A A# B".split())}


def hz(n):
    return 440.0 * 2 ** ((NOTE[n[:-1]] + 12 * (int(n[-1]) + 1) - 69) / 12)


def lowpass(x, fc, order=2):
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(np.fft.rfft(x) / np.sqrt(1 + (f / fc) ** (2 * order)), len(x))


def highpass(x, fc):
    return x - lowpass(x, fc)


class Mix:
    def __init__(self, sec):
        self.n = int(sec * SR)
        self.dry, self.send = np.zeros((2, self.n)), np.zeros((2, self.n))

    def add(self, at, x, gain=1.0, pan=0.0, wet=.25):
        i = int(at * SR)
        x = x[:self.n - i] * gain
        for ch, g in ((0, np.cos((pan + 1) * np.pi / 4)), (1, np.sin((pan + 1) * np.pi / 4))):
            self.dry[ch, i:i + len(x)] += x * g * 1.3
            self.send[ch, i:i + len(x)] += x * g * wet * 1.3

    def master(self, loud, hall=1.3, drive=1.2, air=.5):
        m = int(hall * SR)
        t = np.arange(m) / SR
        out = np.zeros_like(self.dry)
        for ch in (0, 1):                                      # a smooth hall: soft, dark, different left and right
            ir = rng.normal(size=m) * np.exp(-t * 6.9 / hall) * np.minimum(1, t / .012)
            ir = highpass(lowpass(ir, 3800, 1), 180)
            ir = np.concatenate([np.zeros(int(.019 * SR)), ir]) / np.sqrt((ir ** 2).sum())
            size = 2 ** int(np.ceil(np.log2(self.n + len(ir))))
            wet = np.fft.irfft(np.fft.rfft(self.send[ch], size) * np.fft.rfft(ir, size), size)[:self.n]
            out[ch] = self.dry[ch] + wet
        out = np.stack([highpass(c, 32) + air * highpass(c, 1100) for c in out])      # sparkle on top
        out /= np.abs(out).max()
        out = np.tanh(drive * out) / np.tanh(drive)            # gentle glue
        fade = int(.45 * SR)
        out[:, -fade:] *= np.cos(np.linspace(0, np.pi / 2, fade)) ** 2
        return out * loud / np.abs(out).max()


def T(sec):
    return np.arange(int(sec * SR)) / SR


def piano(n, sec=2.2, bright=1.0, decay=1.0):
    """Electric piano: mellow body, a bell-like tine at the start, two slightly detuned copies."""
    f, t = hz(n), T(sec)
    out = 0
    for det, ph in ((-.0011, 0), (.0013, 1.1)):
        w = 2 * np.pi * f * (1 + det) * t
        idx = bright * (1.5 * np.exp(-t / .16) + .35 * np.exp(-t / .9))
        out = out + np.sin(w + ph + idx * np.sin(w))
        out = out + .10 * bright * np.exp(-t / .07) * np.sin(7 * w + ph)
    body = np.exp(-t / (decay * .85 * (220 / f) ** .3))
    return .5 * out * body * np.minimum(1, t / .004)


def pad(n, sec, attack=.25, release=.7, cutoff=1500):
    """Warm analog-style pad: five detuned saws through a soft filter."""
    f, t = hz(n), T(sec)
    out = np.zeros_like(t)
    for det in (-.0062, -.003, 0, .0034, .0058):
        ph = rng.uniform(0, 2 * np.pi)
        for h in range(1, min(24, int(5000 / f)) + 1):
            out += np.sin(2 * np.pi * f * h * (1 + det) * t + ph * h) / h
    env = np.minimum(1, t / attack) ** 1.5 * np.clip((sec - t) / release, 0, 1) ** 1.5
    return .22 * lowpass(out, cutoff) * env


def pluck(n, sec=.9, open_=2600, decay=.22):
    """Modern synth pluck: a filter that snaps shut."""
    f, t = hz(n), T(sec)
    out = np.zeros_like(t)
    for det in (-.002, .0023):
        for h in range(1, min(30, int(9000 / f)) + 1):
            fc = 260 + open_ * np.exp(-t / .055)
            out += np.sin(2 * np.pi * f * h * (1 + det) * t) / h / np.sqrt(1 + (f * h / fc) ** 4)
    return .5 * out * np.exp(-t / decay) * np.minimum(1, t / .002)


def bass(n, sec=1.4, attack=.012, decay=.6):
    f, t = hz(n), T(sec)
    x = np.sin(2 * np.pi * f * t) + .35 * np.sin(4 * np.pi * f * t) + .12 * np.sin(6 * np.pi * f * t)
    return x * np.minimum(1, t / attack) * np.exp(-t / decay)


def thump(sec=.35):
    t = T(sec)
    return np.sin(2 * np.pi * (52 * t - 1.6 * np.exp(-t / .022))) * np.exp(-t / .085) * np.minimum(1, t / .002)


def swell(sec, lo, hi, shape=2.2):
    """Air that opens up: filtered noise rising."""
    x = rng.normal(size=int(sec * SR))
    t = np.linspace(0, 1, len(x))
    return (lowpass(x, lo) * (1 - t) * 1.5 + lowpass(x, hi) * t) * t ** shape * np.clip((1 - t) / .06, 0, 1)


def headsup():             # a breath in, then two hushed notes: something is coming
    m = Mix(2.0)
    m.add(0, swell(.55, 300, 1700), .16, 0, .5)
    for n, p in (("D3", -.4), ("A3", .4), ("E4", 0)):
        m.add(.05, pad(n, 1.5, .42, .8, 900), .34, p, .4)
    m.add(.48, piano("A3", 1.5, .55), .62, -.25, .35)
    m.add(.70, piano("E4", 1.3, .55), .60, .25, .45)
    m.add(.48, bass("D2", 1.2, .03, .5), .42, 0, .05)
    return m.master(.42, air=1.2)


def up():                  # quick climb that opens into a wide, bright chord
    m = Mix(2.7)
    for i, n in enumerate(("D3", "A3", "D4", "F#4")):
        m.add(i * .085, pluck(n, .8, 3200), .55, (-.5, -.2, .2, .5)[i], .3)
        m.add(i * .085, piano(n, 1.4, .9), .30, (-.5, -.2, .2, .5)[i], .3)
    for n, p in (("D3", -.6), ("F#3", .5), ("A3", -.3), ("C#4", .3), ("E4", 0)):
        m.add(.30, pad(n, 2.1, .09, 1.3, 2300), .27, p, .35)
    for n, p, g in (("A4", .3, .5), ("E4", -.3, .45), ("C#4", 0, .35)):
        m.add(.34, piano(n, 2.2, 1.0), g, p, .45)
    m.add(.34, bass("D2", 1.8, .008, .75), .85, 0, .05)
    m.add(.34, thump(), .75, 0, .1)
    return m.master(.62, air=2.2)


def down():                # three deliberate steps down, landing on something deep and dark
    m = Mix(2.6)
    for i, (n, o) in enumerate((("F#4", "B3"), ("D4", "G3"), ("B3", "E3"))):
        m.add(i * .19, piano(n, 1.4, .6), .62, (.45, 0, -.45)[i], .35)
        m.add(i * .19, pluck(o, .7, 1100), .42, (.45, 0, -.45)[i], .25)
    for n, p in (("G2", 0), ("D3", -.5), ("F#3", .5), ("B3", -.2)):
        m.add(.55, pad(n, 1.9, .06, 1.3, 1000), .36, p, .35)
    t = T(1.8)
    glide = 49 + 24.5 * np.exp(-t / .07)
    m.add(.57, np.sin(2 * np.pi * np.cumsum(glide) / SR) * np.exp(-t / .6) * np.minimum(1, t / .006)
          + .4 * np.sin(4 * np.pi * np.cumsum(glide) / SR) * np.exp(-t / .35), 1.0, 0, .05)
    m.add(.57, thump(), .9, 0, .1)
    return m.master(.62)


def win():                 # two big chords, lifting home, with a run of light on top
    m = Mix(3.7)
    for n, p in (("G2", 0), ("D3", -.5), ("F#3", .5), ("A3", -.2), ("B3", .3)):
        m.add(0, pad(n, .75, .04, .35, 2200), .27, p, .3)
        m.add(0, piano(n, 1.0, .9), .36, p, .3)
    m.add(0, bass("G1", .7, .006, .4), .75)
    m.add(0, thump(), .8)
    for n, p in (("D3", -.6), ("A3", .6), ("D4", -.3), ("E4", .3), ("F#4", 0)):
        m.add(.46, pad(n, 3.0, .05, 1.9, 2900), .28, p, .4)
        m.add(.46, piano(n, 2.8, 1.1, 1.3), .36, p, .4)
    m.add(.46, bass("D2", 2.4, .006, 1.0), .9)
    m.add(.46, bass("D1", 2.4, .02, 1.0), .35)
    m.add(.46, thump(), 1.0, 0, .15)
    for i, n in enumerate(("A4", "D5", "E5", "F#5", "A5")):
        m.add(.62 + i * .095, piano(n, 1.8, .55), .26 - i * .02, (-.6, .6, -.3, .3, 0)[i], .9)
    return m.master(.68, hall=2.0, air=2.2)


def loss():                # one soft, low, settled chord. No drama
    m = Mix(2.4)
    for i, n in enumerate(("E2", "B2", "G3", "D4")):
        m.add(i * .028, piano(n, 2.2, .35, 1.2), .55, (-.3, .3, -.15, .15)[i], .4)
    for n, p in (("E3", -.5), ("G3", .5)):
        m.add(.02, pad(n, 2.1, .35, 1.5, 620), .30, p, .4)
    m.add(.75, piano("A3", 1.5, .3), .34, .1, .5)
    return m.master(.40)


def exit_():               # crisp repeated pulse: act now, but composed
    m = Mix(2.3)
    for rep in (0, .78):
        for i, (dt, n) in enumerate(((0, "A3"), (.115, "A3"), (.23, "E4"))):
            for k, p in ((n, -.35), ({"A3": "E3", "E4": "A3"}[n], .35)):
                m.add(rep + dt, pluck(k, .5, 4600, .13), .75, p, .22)
            m.add(rep + dt, bass("A2" if i < 2 else "A1", .5, .003, .12 if i < 2 else .3), .8)
            m.add(rep + dt, thump(.2), .5)
        m.add(rep + .23, pad("C#4", .6, .02, .4, 2600), .28, 0, .4)
    return m.master(.66, hall=.8, drive=1.5)


SOUNDS = {"headsup": headsup, "up": up, "down": down, "win": win, "loss": loss, "exit": exit_}

if __name__ == "__main__":
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    lines, clips = ['"""Alert sounds, built by tools/make_sounds.py: 44.1 kHz stereo, packed as step-to-step changes."""\n', "DATA = {\n"], []
    for name, fn in SOUNDS.items():
        pcm = np.round(fn() * 32767).astype("<i2")
        clips += [pcm, np.zeros((2, SR // 2), "<i2")]
        mid = pcm[0]
        packed = np.stack([mid, pcm[1] - mid])                  # left, then how right differs
        packed = np.diff(np.diff(packed, prepend=np.zeros((2, 1), "<i2"), axis=1), prepend=np.zeros((2, 1), "<i2"), axis=1)
        raw = packed.astype("<i2").tobytes()
        raw = raw[0::2] + raw[1::2]
        z = lzma.compress(raw, preset=9 | lzma.PRESET_EXTREME)
        print(f"{name:8s} {pcm.shape[1] / SR:.1f}s  {len(z) // 1024} KB")
        lines.append(f'    "{name}": (\n' + "\n".join(f'        "{x}"' for x in textwrap.wrap(base64.b85encode(z).decode()
                     if False else base64.b64encode(z).decode(), 110)) + "\n    ),\n")
    with open(os.path.join(here, "sound_data.py"), "w") as f:
        f.write("".join(lines) + "}\n")
    with wave.open("/tmp/preview.wav", "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(np.concatenate(clips, axis=1).T.astype("<i2").tobytes())
