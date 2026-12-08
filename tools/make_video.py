"""Render the 120 s, 6-scene looping test video, synced to the music's kick drum.

usage: python make_video.py music.wav music_kicks.json out.mp4 [--preview t1,t2,...]
Scenes (20 s each, crossfaded, the end blends back into the start):
  aurora · liquid · neon waves · bokeh · tunnel · prism
"""
import json, subprocess, sys, time
from multiprocessing import Pool
import cv2
import numpy as np

W, H = 1920, 1080
FPS = int(next((a.split("=")[1] for a in sys.argv if a.startswith("--fps=")), 60))
DUR = 120.0
NFR = int(DUR * FPS)
SCENE = 20.0
XFADE = 1.6
TAU = 2 * np.pi
KICKS = np.array([])

def init(kicks):
    global KICKS, GRAIN, VIG, STARS, PARTS, SHAPES
    KICKS = np.array(kicks)
    r = np.random.default_rng(11)
    GRAIN = [r.normal(0, 0.9, (H, W, 1)).astype(np.float32)]  # static dither: prevents banding, compresses well
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2)
    VIG = (1 - 0.38 * np.clip(d - 0.45, 0, 1) ** 1.5)[..., None].astype(np.float32)
    STARS = np.column_stack([r.random(260) * W, r.random(260) * H * 0.75, r.random(260) * TAU,
                             r.random(260) * 0.8 + 0.4])
    cols = np.array([[255, 181, 71], [255, 92, 138], [76, 201, 255], [124, 92, 255], [46, 230, 168],
                     [255, 120, 60]], np.float32) / 255
    PARTS = []
    for layer, (n, size, blur) in enumerate(((60, 26, 9), (45, 16, 3), (30, 9, 1))):
        PARTS.append(dict(x=r.random(n), y=r.random(n), sp=r.uniform(0.6, 1.4, n), sz=r.uniform(0.6, 1.4, n) * size,
                          ph=r.random(n) * TAU, col=cols[r.integers(0, len(cols), n)], blur=blur, layer=layer))
    SHAPES = [dict(x=r.random(), y=r.random(), s=r.uniform(60, 190), rot=r.random() * TAU,
                   sp=r.uniform(-0.25, 0.25), drift=r.uniform(0.01, 0.03), sides=int(r.choice([3, 6, 6, 4])),
                   col=cols[r.integers(0, len(cols))]) for _ in range(14)]

def hex2(c): return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], np.float32) / 255

def pulse(t):
    if KICKS.size == 0: return 0.0
    dt = (t - KICKS) % DUR
    dt = dt[dt < 0.6]
    return float(np.sum(np.exp(-dt * 7)))

def smooth(x): x = np.clip(x, 0, 1); return x * x * (3 - 2 * x)

def up(img, w=W, h=H): return cv2.resize(img, (w, h), interpolation=cv2.INTER_CUBIC)

def grad_bg(top, bottom, h=H, w=W):
    a = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    return np.broadcast_to(hex2(top) * (1 - a) + hex2(bottom) * a, (h, w, 3)).copy()

def glow(img, k=4, sigma=12, amt=1.0):
    small = cv2.resize(img, (img.shape[1] // k, img.shape[0] // k), interpolation=cv2.INTER_AREA)
    small = cv2.GaussianBlur(small, (0, 0), sigma)
    return up(small, img.shape[1], img.shape[0]) * amt

def cospal(t, a, b, c, d):  # Inigo Quilez cosine palette
    return a + b * np.cos(TAU * (c * t[..., None] + d))

# ---------------------------------------------------------------- scenes (RGB float 0..1)
def aurora(t, p):
    lw, lh = 480, 270
    x = np.linspace(0, 1, lw, dtype=np.float32)[None, :]
    y = np.linspace(0, 1, lh, dtype=np.float32)[:, None]
    img = grad_bg("#03040f", "#0b1235", lh, lw)
    s = t * TAU / DUR
    layers = [("#19E6C1", 0.42, 0.10, 3, 5), ("#7A5CFF", 0.34, 0.08, 4, 7), ("#FF4FB3", 0.50, 0.06, 5, 9),
              ("#4CC9FF", 0.28, 0.05, 6, 11)]
    for i, (c, base, wdt, f1, f2) in enumerate(layers):
        curve = (base + 0.07 * np.sin(x * f1 * 2.2 + s * (2 + i) + i) + 0.04 * np.sin(x * f2 * 2.0 - s * (3 + i))
                 + 0.02 * np.sin(x * 23 + s * 6 + i * 2))
        dy = y - curve
        band = np.where(dy < 0, np.exp(-(dy / (wdt * 3.2)) ** 2), np.exp(-(dy / (wdt * 0.6)) ** 2))
        rays = (0.72 + 0.16 * np.sin(x * (47 + i * 13) + np.sin(x * 7 + s * 4 + i) * 4)
                + 0.12 * np.sin(x * (113 + i * 7) - s * 9 + np.sin(x * 3 - s * 2) * 6))
        img += (band * rays)[..., None] * hex2(c) * (0.55 + 0.1 * p)
    img = up(img)
    for sx, sy, ph, br in STARS:
        tw = 0.5 + 0.5 * np.sin(t * 2.2 + ph)
        v = br * tw * 0.9
        cv2.circle(img, (int(sx), int(sy)), 1, (v, v, v), -1, cv2.LINE_AA)
    return img + glow(img, 4, 10, 0.35)

def liquid(t, p):
    lw, lh = 480, 270
    x = np.linspace(0, lw / lh, lw, dtype=np.float32)[None, :]
    y = np.linspace(0, 1, lh, dtype=np.float32)[:, None]
    s = t * TAU / DUR
    cols = ["#FF5C8A", "#FFB547", "#7C5CFF", "#4CC9FF", "#2EE6A8", "#FF7A3D", "#C04CFF"]
    field = np.zeros((lh, lw), np.float32); acc = np.zeros((lh, lw, 3), np.float32)
    wsum = np.zeros((lh, lw), np.float32); hilites = []
    for i, c in enumerate(cols):
        cx = lw / lh / 2 + 0.62 * np.sin(s * (2 + i % 3) + i * 1.7)
        cy = 0.5 + 0.33 * np.sin(s * (3 + i % 2) + i * 2.3)
        r = 0.12 + 0.025 * np.sin(s * 5 + i) + 0.01 * p
        f = r * r / ((x - cx) ** 2 + (y - cy) ** 2 + 1e-4)
        hilites.append((cx - r * 0.35, cy - r * 0.4, r))
        field += f; acc += (f ** 3)[..., None] * hex2(c); wsum += f ** 3
    col = acc / (wsum[..., None] + 1e-6)
    inside = smooth((field - 0.95) / 0.12)
    shade = 0.6 + 0.4 * smooth((field - 1.0) / 2.5)
    spec = np.zeros((lh, lw), np.float32)
    for (hx, hy, hr) in hilites:
        spec += np.exp(-((x - hx) ** 2 + (y - hy) ** 2) / (hr * 0.33) ** 2)
    spec = np.clip(spec, 0, 1) * inside * 0.32
    bg = grad_bg("#0d0620", "#1a0b33", lh, lw)
    img = bg * (1 - inside[..., None]) + col * (inside * shade)[..., None]
    rim = np.exp(-((field - 1.0) / 0.08) ** 2)[..., None] * 0.5
    img += rim * col + spec[..., None]
    img = up(img)
    return img + glow(img, 4, 18, 0.45)

def neon(t, p):
    img = grad_bg("#050314", "#0c0626")
    xs = np.linspace(-40, W + 40, 260)
    s = t * TAU / DUR
    n = 16
    canvas = np.zeros((H, W, 3), np.float32)
    for i in range(n):
        u = i / (n - 1)
        col = cospal(np.array(u + t / 40), np.array([0.6, 0.5, 0.6]), np.array([0.45, 0.45, 0.4]),
                     np.array([1.0, 1.0, 1.0]), np.array([0.0, 0.33, 0.67]))
        env = np.sin(np.pi * (xs + 40) / (W + 80)) ** 1.2
        amp = (110 + 70 * np.sin(s * 3 + i * 0.4)) * (1 + 0.25 * p)
        yv = (H * 0.5 + (u - 0.5) * 260 + amp * env * np.sin(xs / W * TAU * 1.3 + s * 8 + i * 0.32)
              + 40 * env * np.sin(xs / W * TAU * 3.1 - s * 12 + i * 0.5))
        pts = np.column_stack([xs, yv]).astype(np.int32)
        cv2.polylines(canvas, [pts], False, tuple(float(v) for v in np.clip(col, 0, 1)), 3, cv2.LINE_AA)
    out = img + canvas * 0.95 + glow(canvas, 4, 14, 1.6 + 0.8 * p) + glow(canvas, 8, 30, 0.9)
    return out

def bokeh(t, p):
    lw, lh = 960, 540
    img = grad_bg("#14051a", "#2a0d2e", lh, lw)
    for L in PARTS:
        layer = np.zeros((lh, lw, 3), np.float32)
        speed = (0.010, 0.018, 0.03)[L["layer"]]
        yy = ((L["y"] - t * speed * L["sp"] * 120 / DUR * 8) % 1.2 - 0.1) * lh
        xx = (L["x"] + 0.02 * np.sin(t * 0.5 + L["ph"])) * lw
        for k in range(len(yy)):
            c = L["col"][k] * (0.5 + 0.5 * np.sin(t * 1.3 + L["ph"][k]) ** 2) * (0.75 + 0.25 * p)
            cv2.circle(layer, (int(xx[k]), int(yy[k])), int(L["sz"][k]), tuple(float(v) for v in c), -1, cv2.LINE_AA)
        if L["blur"] > 1:
            layer = cv2.GaussianBlur(layer, (0, 0), L["blur"])
        img += layer * (0.55, 0.75, 0.9)[L["layer"]]
    img = up(img)
    return img + glow(img, 4, 16, 0.5)

def tunnel(t, p):
    lw, lh = 960, 540
    yy, xx = np.mgrid[0:lh, 0:lw].astype(np.float32)
    cx = lw / 2 + 70 * np.sin(t * 0.35); cy = lh / 2 + 40 * np.cos(t * 0.27)
    dx, dy = (xx - cx) / lh, (yy - cy) / lh
    r = np.sqrt(dx * dx + dy * dy) + 1e-3
    a = np.arctan2(dy, dx)
    u = 0.5 / r + t * 1.6                       # depth
    v = a * 12 / TAU + u * 0.35 + t * 0.15      # angle (12 lanes, gentle twist; integer -> seamless)
    fu = np.abs((u * 2) % 1 - 0.5); fv = np.abs(v % 1 - 0.5)
    w = 0.02 + 0.03 * np.clip(r, 0, 1)
    lines = np.exp(-((0.5 - fu) / w) ** 2) + np.exp(-((0.5 - fv) / (w * 1.4)) ** 2) * 0.8
    cells = 0.10 * (0.5 + 0.5 * np.cos(TAU * (np.floor(u * 2) * 0.37 + (np.floor(v) % 12) * 0.21)))
    col = cospal(u * 0.08 + 0.15 * np.cos(a), np.array([0.55, 0.45, 0.65]), np.array([0.45, 0.45, 0.35]),
                 np.array([1.0, 1.0, 1.0]), np.array([0.0, 0.3, 0.62]))
    fog = np.clip((r - 0.02) * 3.0, 0, 1) ** 1.3
    img = np.clip(col, 0, 1) * ((lines * (1 + 0.5 * p) + cells) * fog)[..., None]
    img += grad_bg("#05030f", "#0b0620", lh, lw)
    img += np.exp(-(r / 0.08) ** 2)[..., None] * np.array([0.9, 0.8, 1.0], np.float32) * 0.5
    img = up(img)
    return img + glow(img, 4, 12, 0.9)

def prism(t, p):
    lw, lh = 960, 540
    yy, xx = np.mgrid[0:lh, 0:lw].astype(np.float32)
    dx, dy = (xx - lw / 2) / lh, (yy - lh * 0.55) / lh
    a = np.arctan2(dy, dx); r = np.sqrt(dx * dx + dy * dy)
    s = t * TAU / DUR
    rays = 0.5 + 0.5 * np.cos(a * 9 + s * 3 + 0.6 * np.sin(r * 6 - s * 8))
    col = cospal(a / TAU + s * 0.5 + r * 0.25, np.array([0.55, 0.5, 0.6]), np.array([0.45, 0.4, 0.4]),
                 np.array([1.0, 1.0, 1.0]), np.array([0.05, 0.38, 0.7]))
    falloff = np.exp(-r * 1.6)
    img = grad_bg("#06041a", "#120a2e", lh, lw) + np.clip(col, 0, 1) * (rays ** 3 * falloff * (0.7 + 0.25 * p))[..., None]
    img = up(img)
    shapes = np.zeros((H, W, 3), np.float32)
    for sh in SHAPES:
        cx = (sh["x"] + 0.05 * np.sin(t * 0.3 + sh["rot"])) * W
        cy = ((sh["y"] - t * sh["drift"]) % 1.2 - 0.1) * H
        rot = sh["rot"] + t * sh["sp"]
        size = sh["s"] * (1 + 0.06 * p)
        ang = rot + np.arange(sh["sides"]) * TAU / sh["sides"]
        pts = np.column_stack([cx + size * np.cos(ang), cy + size * np.sin(ang)]).astype(np.int32)
        fill = np.zeros_like(shapes)
        cv2.fillPoly(fill, [pts], tuple(float(v) for v in sh["col"] * 0.12), cv2.LINE_AA)
        shapes += fill
        cv2.polylines(shapes, [pts], True, tuple(float(v) for v in sh["col"]), 2, cv2.LINE_AA)
    return img + shapes + glow(shapes, 4, 12, 1.4)

SCENES = [aurora, liquid, neon, bokeh, tunnel, prism]

def frame(i):
    t = i / FPS
    p = pulse(t)
    k = int(t // SCENE) % len(SCENES)
    local = t - k * SCENE
    img = SCENES[k](t, p)
    if local > SCENE - XFADE / 2:          # blend into the next scene
        w = smooth((local - (SCENE - XFADE / 2)) / XFADE)
        nxt = (k + 1) % len(SCENES)
        tn = t if nxt else t - DUR         # next of the last scene is the first one, from the loop start
        img = img * (1 - w) + SCENES[nxt](tn, p) * w
    elif local < XFADE / 2:                # second half of the blend from the previous scene
        w = smooth((local + XFADE / 2) / XFADE)
        prv = (k - 1) % len(SCENES)
        tp = t if k else t + DUR
        img = SCENES[prv](tp, p) * (1 - w) + img * w
    img = img * VIG * (1 + 0.05 * p)
    img = img / (1 + 0.25 * np.maximum(img - 0.8, 0))          # soft highlight roll-off
    out = np.clip(img * 255 + GRAIN[i % len(GRAIN)], 0, 255).astype(np.uint8)
    return out.tobytes()

if __name__ == "__main__":
    wav, kicks_json, out = sys.argv[1:4]
    kicks = json.load(open(kicks_json))["kicks"]
    if "--preview" in sys.argv:
        times = [float(v) for v in sys.argv[sys.argv.index("--preview") + 1].split(",")]
        init(kicks)
        tiles = []
        for tt in times:
            t0 = time.time()
            f = np.frombuffer(frame(int(tt * FPS)), np.uint8).reshape(H, W, 3)
            print(f"t={tt}: {time.time()-t0:.2f}s", flush=True)
            tiles.append(cv2.resize(f, (640, 360), interpolation=cv2.INTER_AREA))
        while len(tiles) % 3: tiles.append(np.zeros_like(tiles[0]))
        rows = [np.hstack(tiles[j:j + 3]) for j in range(0, len(tiles), 3)]
        cv2.imwrite(out, cv2.cvtColor(np.vstack(rows), cv2.COLOR_RGB2BGR))
        sys.exit()
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", wav,
                           "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-x264-params", "aq-mode=3:aq-strength=0.9", "-pix_fmt", "yuv420p",
                           "-profile:v", "high", "-c:a", "aac", "-b:a", "192k", "-shortest",
                           "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    t0 = time.time()
    with Pool(2, initializer=init, initargs=(kicks,)) as pool:
        for i, buf in enumerate(pool.imap(frame, range(NFR), chunksize=4)):
            ff.stdin.write(buf)
            if i % 300 == 0:
                print(f"{i}/{NFR}  {time.time()-t0:.0f}s", flush=True)
    ff.stdin.close(); ff.wait()
    print("done", f"{time.time()-t0:.0f}s")
