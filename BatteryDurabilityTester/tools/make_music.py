"""Synthesize a seamlessly looping 120 s ambient-electronic track (96 BPM, 48 bars).

All echoes and reverb are circular, so the end flows straight back into the start.
Writes <out>.wav and <out>_kicks.json (kick times, used to make the video pulse).
"""
import json, sys
import numpy as np
from scipy import signal

SR = 44100
BPM = 96
BEAT = 60 / BPM
BAR = 4 * BEAT
BARS = 48
DUR = BARS * BAR                      # 120 s
N = int(round(DUR * SR))
rng = np.random.default_rng(3)
out = sys.argv[1]

def hz(m): return 440.0 * 2 ** ((m - 69) / 12)

# Am9 – Fmaj7 – Cmaj7 – G6, 2 bars each
CHORDS = [[57, 60, 64, 67, 71], [53, 57, 60, 64, 69], [48, 55, 59, 64, 67], [55, 59, 62, 64, 67]]
ROOTS = [45, 41, 48, 43]

def chord_at(bar): return (bar // 2) % 4

L = np.zeros(N); R = np.zeros(N)            # dry bus
RL = np.zeros(N); RR = np.zeros(N)          # reverb send bus
DL = np.zeros(N); DR = np.zeros(N)          # delay send bus
kick_env = np.zeros(N)

def add(buf, start, x):
    i = int(round(start * SR)) % N
    n = len(x)
    end = i + n
    if end <= N:
        buf[i:end] += x
    else:
        buf[i:] += x[:N - i]
        buf[:end - N] += x[N - i:]

def lp(x, fc, order=2):
    b, a = signal.butter(order, fc / (SR / 2))
    return signal.lfilter(b, a, x)

def hp(x, fc, order=2):
    b, a = signal.butter(order, fc / (SR / 2), "high")
    return signal.lfilter(b, a, x)

# ---------------------------------------------------------------- arrangement
def has(part, bar):
    full = 16 <= bar < 32 or 40 <= bar < 46
    return {
        "arp": bar >= 4 and not (46 <= bar),
        "arp_soft": bar < 4 or bar >= 46,
        "hats": 8 <= bar < 46 and not (32 <= bar < 36),
        "kick": full,
        "clap": full,
        "bass": 16 <= bar < 46,
        "melody": 20 <= bar < 32 or 40 <= bar < 46,
        "riser": 38 <= bar < 40,
    }[part]

# ---------------------------------------------------------------- pads
def saw_voice(f, n, phase):
    t = np.arange(n) / SR
    return signal.sawtooth(2 * np.pi * f * t + phase)

for seg in range(BARS // 2):
    bar = seg * 2
    notes = CHORDS[chord_at(bar)]
    seg_len = 2 * BAR
    n = int((seg_len + 1.2) * SR)
    x = np.zeros((2, n))
    for m in notes:
        for d, pan in ((-0.09, 0.2), (0.0, 0.5), (0.11, 0.8)):
            v = saw_voice(hz(m) * 2 ** (d / 12), n, rng.random() * 6.28)
            x[0] += v * (1 - pan); x[1] += v * pan
    t = np.arange(n) / SR
    env = np.minimum(1, t / 0.6) * np.clip((seg_len + 1.2 - t) / 1.2, 0, 1)
    sweep = 900 + 700 * np.sin(2 * np.pi * (bar / BARS))  # slow brightness change
    for c in range(2):
        x[c] = lp(lp(x[c], sweep), sweep) * env * 0.035
    add(L, bar * BAR - 0.3, x[0]); add(R, bar * BAR - 0.3, x[1])
    add(RL, bar * BAR - 0.3, x[0] * 0.8); add(RR, bar * BAR - 0.3, x[1] * 0.8)

# ---------------------------------------------------------------- pluck arp
def pluck(f, dur=0.5, bright=1.0):
    n = int(dur * SR); t = np.arange(n) / SR
    x = (np.sin(2 * np.pi * f * t) + 0.35 * np.sin(4 * np.pi * f * t + 0.3)
         + 0.15 * bright * signal.sawtooth(2 * np.pi * f * t))
    return x * np.exp(-t * 9) * np.minimum(1, t / 0.003)

ARP = [0, 2, 1, 3, 2, 4, 3, 1]
s16 = BEAT / 4
for bar in range(BARS):
    soft = has("arp_soft", bar)
    if not (has("arp", bar) or soft):
        continue
    notes = CHORDS[chord_at(bar)]
    for k in range(16):
        if soft and k % 2:
            continue
        m = notes[ARP[k % 8] % len(notes)] + 12 + (12 if k >= 8 and (bar % 2) else 0)
        vel = (0.10 if soft else 0.14) * (1.0 if k % 4 == 0 else 0.75)
        x = pluck(hz(m)) * vel
        pan = 0.5 + 0.35 * np.sin(k * 0.8 + bar)
        add(L, bar * BAR + k * s16, x * (1 - pan)); add(R, bar * BAR + k * s16, x * pan)
        add(DL, bar * BAR + k * s16, x * 0.5); add(DR, bar * BAR + k * s16, x * 0.5)
        add(RL, bar * BAR + k * s16, x * 0.4); add(RR, bar * BAR + k * s16, x * 0.4)

# ---------------------------------------------------------------- bell melody
MELODY = [  # (bar offset in 8-bar phrase, beat, midi, length beats)
    (0, 0, 76, 1.5), (0, 1.5, 74, 0.5), (0, 2, 72, 2), (1, 0, 71, 1), (1, 1, 72, 1), (1, 2, 76, 2),
    (2, 0, 77, 1.5), (2, 1.5, 76, 0.5), (2, 2, 72, 2), (3, 0, 69, 3),
    (4, 0, 72, 1.5), (4, 1.5, 74, 0.5), (4, 2, 76, 2), (5, 0, 79, 2), (5, 2, 76, 2),
    (6, 0, 74, 1.5), (6, 1.5, 72, 0.5), (6, 2, 74, 2), (7, 0, 71, 3),
]
def bell(f, dur):
    n = int((dur + 1.5) * SR); t = np.arange(n) / SR
    mod = 2.0 * np.exp(-t * 3) * np.sin(2 * np.pi * f * 3.5 * t)
    return np.sin(2 * np.pi * f * t + mod) * np.exp(-t * 2.2) * np.minimum(1, t / 0.005)
for bar in range(BARS):
    if not has("melody", bar):
        continue
    for ob, bt, m, ln in MELODY:
        if ob == bar % 8:
            x = bell(hz(m), ln * BEAT) * 0.11
            add(L, bar * BAR + bt * BEAT, x * 0.55); add(R, bar * BAR + bt * BEAT, x * 0.45)
            add(DL, bar * BAR + bt * BEAT, x * 0.6); add(DR, bar * BAR + bt * BEAT, x * 0.6)
            add(RL, bar * BAR + bt * BEAT, x * 0.7); add(RR, bar * BAR + bt * BEAT, x * 0.7)

# ---------------------------------------------------------------- drums
def kick():
    n = int(0.45 * SR); t = np.arange(n) / SR
    f = 45 + 95 * np.exp(-t * 28)
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = np.sin(ph) * np.exp(-t * 7.5)
    click = hp(rng.standard_normal(n) * np.exp(-t * 300), 2000) * 0.25
    return np.tanh((x + click) * 1.6) * 0.55

def hat(open_=False):
    n = int((0.25 if open_ else 0.06) * SR); t = np.arange(n) / SR
    x = hp(rng.standard_normal(n), 7000, 4) * np.exp(-t * (14 if open_ else 70))
    return x * 0.06

def clap():
    n = int(0.4 * SR); t = np.arange(n) / SR
    env = sum(np.exp(-np.maximum(t - d, 0) * 60) * (t >= d) for d in (0, 0.011, 0.022))
    x = signal.lfilter(*signal.butter(2, [900 / (SR / 2), 3500 / (SR / 2)], "band"),
                       rng.standard_normal(n)) * env * np.exp(-t * 10)
    return x * 0.3

kick_times = []
K = kick()
for bar in range(BARS):
    for b in range(4):
        t0 = bar * BAR + b * BEAT
        if has("kick", bar):
            add(L, t0, K); add(R, t0, K); kick_times.append(round(t0, 4))
            n = int(0.5 * SR); tt = np.arange(n) / SR
            add(kick_env, t0, np.exp(-tt * 8))
            if b in (1, 3) and has("clap", bar):
                c = clap(); add(L, t0, c); add(R, t0, c * 0.9); add(RL, t0, c * 0.6); add(RR, t0, c * 0.6)
        if has("hats", bar):
            h = hat(open_=False)
            add(L, t0 + BEAT / 2, h * 0.8); add(R, t0 + BEAT / 2, h)
            if has("kick", bar):
                add(L, t0 + BEAT / 4, h * 0.4); add(R, t0 + 3 * BEAT / 4, h * 0.4)

# ---------------------------------------------------------------- bass
for bar in range(BARS):
    if not has("bass", bar):
        continue
    root = ROOTS[chord_at(bar)]
    for e in range(8):
        n = int(BEAT / 2 * SR); t = np.arange(n) / SR
        f = hz(root - 12 if e % 2 == 0 else root)
        x = np.tanh(1.8 * np.sin(2 * np.pi * f * t)) * np.minimum(1, t / 0.01) * np.exp(-t * 3)
        x = lp(x, 400) * 0.16
        add(L, bar * BAR + e * BEAT / 2, x); add(R, bar * BAR + e * BEAT / 2, x)

# ---------------------------------------------------------------- riser
for bar in range(BARS):
    if has("riser", bar) and bar % 2 == 0:
        n = int(2 * BAR * SR); t = np.arange(n) / SR
        noise = rng.standard_normal(n)
        x = np.zeros(n)
        for i in range(0, n, 4410):  # stepped filter sweep
            fc = 300 + 7000 * (i / n) ** 2
            seg = noise[i:i + 4410]
            x[i:i + 4410] = signal.lfilter(*signal.butter(2, fc / (SR / 2)), seg)
        x *= (t / t[-1]) ** 2 * 0.09
        add(L, bar * BAR, x); add(R, bar * BAR, x * 0.9); add(RL, bar * BAR, x); add(RR, bar * BAR, x)

# ---------------------------------------------------------------- sidechain + effects
duck = 1 - 0.55 * np.clip(kick_env, 0, 1)
for buf in (L, R):
    buf *= duck ** 0.6

beat_n = int(round(BEAT * SR))
dotted = int(round(0.75 * BEAT * SR))
dl, dr = np.zeros(N), np.zeros(N)
for k in range(1, 6):  # ping-pong delay, circular so it wraps across the loop point
    g = 0.45 ** k
    src = DL if k % 2 else DR
    (dl if k % 2 else dr)[:] += np.roll(lp(src, 3500), k * dotted) * g

def ir(seconds, seed):
    r = np.random.default_rng(seed)
    n = int(seconds * SR); t = np.arange(n) / SR
    return r.standard_normal(n) * np.exp(-t * 6.9 / seconds) * np.minimum(1, t / 0.02)

def circ_conv(x, h):
    H = np.fft.rfft(h, N)
    return np.fft.irfft(np.fft.rfft(x) * H, N)

rev_l = circ_conv(hp(RL + dl * 0.5, 200), ir(3.2, 1)) * 0.05
rev_r = circ_conv(hp(RR + dr * 0.5, 200), ir(3.2, 2)) * 0.05

mix_l = L + dl * 0.55 + rev_l
mix_r = R + dr * 0.55 + rev_r
mix = np.stack([mix_l, mix_r], axis=1)
mix = hp(mix.T, 30).T
mix = np.tanh(mix * 1.15)
mix /= np.max(np.abs(mix)) / 0.89

import wave
pcm = (mix * 32767).astype("<i2")
with wave.open(out + ".wav", "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
json.dump({"duration": DUR, "bpm": BPM, "kicks": kick_times}, open(out + "_kicks.json", "w"))
print("ok", DUR, "s, rms", float(np.sqrt(np.mean(mix ** 2))), "kicks", len(kick_times))
