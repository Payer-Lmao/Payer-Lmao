#!/usr/bin/env python3
"""Renders the stickman fight banner (assets/fight-dark.gif, assets/fight-light.gif).

    pip install pillow   # ffmpeg must be on PATH
    python3 tools/stickfight.py [dark|light] [--sheet out.png t0 t1 n]

Every frame is a pure function of time, so the loop is seamless: poses are
keyframed (IK targets), effects are evaluated from the HITS list below.
"""
import math, os, random, subprocess, sys
from multiprocessing import Pool
from PIL import Image, ImageDraw, ImageFont

W, H, SS, FPS, T = 1000, 424, 3, 25, 10.4
FLOOR = 300
FONT = os.environ.get("FIGHT_FONT", "/usr/share/fonts/opentype/inter/Inter-Black.otf")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

THEMES = {
    "dark": dict(bg="#0d1117", line="#30363d", fg="#e6edf3", a="#ff6b35", b="#e6edf3",
                 cells=["#161b22", "#4a2415", "#8a3d1f", "#c9532a", "#ff6b35"], dust="#6e7681"),
    "light": dict(bg="#ffffff", line="#d1d9e0", fg="#1f2328", a="#f2571d", b="#1f2328",
                  cells=["#ebedf0", "#ffd9c9", "#ffb08f", "#ff8757", "#f2571d"], dust="#afb8c1"),
}
rgb = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
mix = lambda a, b, k: tuple(round(x + (y - x) * max(0, min(1, k))) for x, y in zip(a, b))
clamp = lambda x, a=0., b=1.: max(a, min(b, x))

# ---------------------------------------------------------------- poses
# hip: pelvis height, lean: torso lean (deg, + = forward), rot: whole body spin,
# fh/bh: front/back hand from shoulder, ff/bf: front/back foot from ground root.
def P(hip=50, lean=10, fh=(23, 5), bh=(14, -3), ff=(19, 0), bf=(-21, 0), rot=0, head=0):
    return dict(hip=hip, lean=lean, fh=fh, bh=bh, ff=ff, bf=bf, rot=rot, head=head)

POSE = dict(
    guard=P(),
    ready=P(hip=45, lean=18, fh=(22, 2), bh=(10, -6), ff=(24, 0), bf=(-26, 0)),
    jab=P(hip=47, lean=17, fh=(43, 2), bh=(10, -4), ff=(30, 0), bf=(-27, 0)),
    cross=P(hip=45, lean=28, fh=(8, -6), bh=(43, 1), ff=(30, 0), bf=(-32, 0)),
    body=P(hip=36, lean=34, fh=(42, 0), bh=(8, 2), ff=(32, 0), bf=(-30, 0)),
    wind=P(hip=46, lean=-6, fh=(18, 6), bh=(-22, -20), ff=(22, 0), bf=(-25, 0)),
    block=P(hip=46, lean=-4, fh=(17, 14), bh=(13, 9), ff=(18, 0), bf=(-27, 0), head=-6),
    duck=P(hip=29, lean=44, fh=(16, 4), bh=(6, 0), ff=(26, 0), bf=(-26, 0), head=8),
    gut=P(hip=45, lean=20, fh=(12, -26), bh=(4, -24), ff=(14, 0), bf=(-24, 0), head=18),
    hurt=P(hip=47, lean=-26, fh=(22, 12), bh=(8, 24), ff=(24, 0), bf=(-20, 0), head=-22),
    slide=P(hip=34, lean=26, fh=(20, -34), bh=(-28, -24), ff=(36, 0), bf=(-34, 0)),
    sweepw=P(hip=28, lean=-8, fh=(18, 4), bh=(-22, -12), ff=(4, 2), bf=(-18, 0)),
    sweep=P(hip=25, lean=-26, fh=(18, 10), bh=(-20, -30), ff=(56, 7), bf=(-14, 0)),
    tuck=P(hip=52, lean=18, fh=(22, 8), bh=(-10, 14), ff=(16, 28), bf=(-4, 24)),
    airkick=P(hip=50, lean=-22, fh=(10, 10), bh=(-24, 12), ff=(50, 32), bf=(4, 24)),
    flykick=P(hip=50, lean=-46, fh=(14, 12), bh=(-26, 4), ff=(54, 44), bf=(12, 36)),
    crouch=P(hip=26, lean=36, fh=(12, -24), bh=(-14, -32), ff=(20, 0), bf=(-22, 0)),
    upper=P(hip=55, lean=-10, fh=(9, 42), bh=(4, -12), ff=(16, 0), bf=(-18, 3)),
    limp=P(hip=50, lean=-16, fh=(18, 30), bh=(-4, 36), ff=(26, 6), bf=(8, 0), head=-22),
    limp2=P(hip=50, lean=10, fh=(30, 22), bh=(14, 32), ff=(24, 18), bf=(-6, 10), head=10),
    lie=P(hip=8, lean=-84, fh=(-4, 38), bh=(-12, 30), ff=(50, 2), bf=(42, 1), head=-4),
    kip=P(hip=24, lean=-62, fh=(-14, -8), bh=(-20, -8), ff=(18, 56), bf=(6, 54)),
    heel=P(hip=50, lean=-20, fh=(12, 12), bh=(-18, -26), ff=(50, 46), bf=(-8, 30)),
    taunt1=P(hip=52, lean=-4, fh=(38, 4), bh=(-6, -26), ff=(18, 0), bf=(-18, 0)),
    taunt2=P(hip=52, lean=-4, fh=(25, 15), bh=(-6, -26), ff=(18, 0), bf=(-18, 0)),
    flip=P(hip=46, lean=52, fh=(18, -18), bh=(8, -24), ff=(20, 28), bf=(10, 24)),
    clash0=P(hip=36, lean=8, fh=(18, 4), bh=(-27, -18), ff=(26, 0), bf=(-34, 0)),
    clash=P(hip=42, lean=32, fh=(-10, -10), bh=(43, 1), ff=(34, 0), bf=(-38, 0)),
)

# ---------------------------------------------------------------- choreography
# (time, pose, x, height, facing, easing into this key[, rot])
# 'run' as easing plays a run cycle between the two keys.
A = [
    (0.00, "guard", 290, 0, 1, "io"), (0.60, "ready", 288, 0, 1, "io"),
    (1.22, "ready", 462, 0, 1, "run"), (1.34, "jab", 470, 0, 1, "out"), (1.44, "jab", 472, 0, 1, "lin"),
    (1.60, "wind", 468, 0, 1, "io"), (1.72, "cross", 478, 0, 1, "out"), (1.86, "cross", 480, 0, 1, "lin"),
    (2.00, "gut", 458, 0, 1, "out"), (2.14, "gut", 450, 0, 1, "lin"),
    (2.28, "block", 456, 0, 1, "out"), (2.46, "block", 449, 0, 1, "out"),
    (2.60, "sweepw", 454, 0, 1, "io"), (2.74, "sweep", 462, 0, 1, "out"), (2.86, "sweep", 463, 0, 1, "lin"),
    (3.00, "ready", 462, 0, 1, "io"), (3.06, "hurt", 456, 0, 1, "out"), (3.14, "hurt", 452, 0, 1, "lin"),
    (3.30, "slide", 395, 0, 1, "lin"), (3.62, "slide", 344, 0, 1, "out"),
    (3.84, "crouch", 352, 0, 1, "io"), (3.96, "upper", 384, 3, 1, "out"), (4.08, "upper", 386, 5, 1, "lin"),
    (4.22, "crouch", 392, 0, 1, "io"), (4.48, "tuck", 486, 78, 1, "out"), (4.60, "heel", 522, 84, 1, "out"),
    (4.70, "heel", 528, 82, 1, "lin"), (4.98, "crouch", 590, 0, 1, "in"), (5.22, "guard", 590, 0, 1, "io"),
    (5.42, "taunt1", 588, 0, 1, "io"), (5.56, "taunt2", 588, 0, 1, "io"), (5.70, "taunt1", 588, 0, 1, "io"),
    (5.84, "taunt2", 588, 0, 1, "io"), (6.06, "ready", 586, 0, 1, "io"),
    (6.22, "duck", 584, 0, 1, "out"), (6.44, "duck", 588, 0, 1, "lin"),
    (6.62, "ready", 586, 0, -1, "io"), (6.96, "ready", 500, 0, -1, "run"),
    (7.04, "crouch", 480, 0, -1, "out"), (7.24, "flip", 424, 92, -1, "out", -150),
    (7.44, "flip", 352, 60, -1, "lin", -330), (7.56, "crouch", 326, 0, -1, "in", -360),
    (7.57, "crouch", 326, 0, -1, "lin", 0), (7.68, "ready", 332, 0, 1, "io"),
    (7.80, "jab", 352, 0, 1, "out"), (7.88, "jab", 353, 0, 1, "lin"),
    (7.98, "block", 356, 0, 1, "out"), (8.08, "block", 352, 0, 1, "out"),
    (8.20, "cross", 376, 0, 1, "out"), (8.30, "cross", 378, 0, 1, "lin"),
    (8.58, "clash0", 380, 0, 1, "io"), (8.74, "clash0", 378, 0, 1, "io"),
    (8.84, "clash", 444, 0, 1, "in"), (9.00, "clash", 445, 0, 1, "lin"),
    (9.14, "slide", 392, 0, 1, "lin"), (9.62, "slide", 294, 0, 1, "out"),
    (9.98, "guard", 290, 0, 1, "io"), (10.4, "guard", 290, 0, 1, "io"),
]
B = [
    (0.00, "guard", 710, 0, -1, "io"), (0.60, "ready", 712, 0, -1, "io"),
    (1.22, "ready", 546, 0, -1, "run"), (1.33, "block", 542, 0, -1, "out"), (1.46, "block", 548, 0, -1, "out"),
    (1.60, "ready", 546, 0, -1, "io"), (1.70, "duck", 560, 0, -1, "out"), (1.86, "duck", 556, 0, -1, "lin"),
    (1.96, "body", 543, 0, -1, "out"), (2.08, "body", 540, 0, -1, "lin"),
    (2.18, "wind", 536, 0, -1, "io"), (2.30, "cross", 530, 0, -1, "out"), (2.42, "cross", 528, 0, -1, "lin"),
    (2.60, "crouch", 520, 0, -1, "io"), (2.76, "tuck", 520, 56, -1, "out"), (2.92, "tuck", 516, 62, -1, "lin"),
    (3.04, "airkick", 510, 40, -1, "out"), (3.14, "airkick", 508, 36, -1, "lin"),
    (3.28, "crouch", 502, 0, -1, "in"), (3.40, "ready", 498, 0, -1, "io"), (3.82, "ready", 440, 0, -1, "run"),
    (3.90, "wind", 436, 0, -1, "io"), (3.97, "limp", 434, 6, -1, "out", 10), (4.08, "limp", 436, 10, -1, "lin", 14),
    (4.34, "limp", 545, 112, -1, "out", 62), (4.44, "limp2", 572, 112, -1, "out", 80),
    (4.61, "limp2", 598, 92, -1, "lin", 84), (4.70, "limp2", 602, 90, -1, "lin", 84),
    (4.86, "lie", 690, 0, -1, "in", 0), (4.98, "lie", 712, 14, -1, "out", 0), (5.10, "lie", 732, 0, -1, "in", 0),
    (5.34, "lie", 744, 0, -1, "out"), (5.56, "kip", 746, 0, -1, "io"), (5.70, "tuck", 736, 16, -1, "out"),
    (5.80, "crouch", 728, 0, -1, "in"), (5.94, "ready", 722, 0, -1, "io"),
    (6.12, "crouch", 686, 0, -1, "run"), (6.24, "flykick", 628, 62, -1, "out"),
    (6.42, "flykick", 524, 66, -1, "lin"), (6.58, "crouch", 452, 0, -1, "in"), (6.70, "slide", 424, 0, 1, "io"),
    (6.84, "ready", 414, 0, 1, "io"), (7.00, "wind", 414, 0, 1, "io"), (7.12, "cross", 430, 0, 1, "out"),
    (7.24, "cross", 434, 0, 1, "lin"), (7.50, "ready", 430, 0, 1, "io"), (7.68, "ready", 424, 0, -1, "io"),
    (7.79, "block", 424, 0, -1, "out"), (7.88, "block", 430, 0, -1, "out"),
    (7.99, "jab", 426, 0, -1, "out"), (8.08, "jab", 426, 0, -1, "lin"),
    (8.21, "hurt", 440, 0, -1, "out"), (8.30, "hurt", 446, 0, -1, "lin"),
    (8.58, "clash0", 614, 0, -1, "out"), (8.74, "clash0", 616, 0, -1, "io"),
    (8.84, "clash", 552, 0, -1, "in"), (9.00, "clash", 551, 0, -1, "lin"),
    (9.14, "slide", 606, 0, -1, "lin"), (9.62, "slide", 706, 0, -1, "out"),
    (9.98, "guard", 710, 0, -1, "io"), (10.4, "guard", 710, 0, -1, "io"),
]
# (time, x, y above floor, power) -> spark + ripple through the contribution graph
HITS = [(1.34, 522, 92, .35), (1.97, 474, 66, .5), (2.30, 472, 88, .35), (3.05, 458, 84, .6),
        (3.96, 416, 118, .8), (4.61, 578, 134, .7), (4.86, 712, 0, 1.5), (7.56, 326, 0, .45),
        (7.80, 404, 92, .35), (7.99, 376, 92, .35), (8.20, 428, 96, .55), (8.84, 498, 82, 1.7)]
POP = [(4.86, 712, 62, 15), (8.84, 498, 84, 20)]                      # cells knocked loose
DUST = [(0.68, 270, -1), (0.68, 732, 1), (3.18, 430, -1), (3.34, 385, -1), (4.24, 385, -1), (4.88, 712, 1),
        (4.90, 700, -1), (5.0, 745, 1), (6.14, 700, 1), (6.60, 448, -1), (7.56, 326, -1), (7.56, 330, 1),
        (9.05, 420, -1), (9.05, 580, 1), (9.2, 375, -1), (9.2, 625, 1), (9.35, 335, -1), (9.35, 665, 1)]
TRAILS = {  # (start, end, limb) swooshes
    "A": [(1.24, 1.44, "fh"), (1.62, 1.84, "bh"), (2.62, 2.86, "ff"), (3.85, 4.06, "fh"), (4.48, 4.70, "ff"),
          (7.70, 7.86, "fh"), (8.10, 8.28, "bh"), (8.75, 8.92, "bh")],
    "B": [(1.88, 2.06, "fh"), (2.20, 2.40, "bh"), (2.93, 3.12, "ff"), (6.14, 6.5, "ff"), (7.02, 7.22, "bh"),
          (7.90, 8.06, "fh"), (8.75, 8.92, "bh")]}
LETTER_HITS = [(4.34, 3, 30), (4.36, 4, 16), (4.38, 2, 10), (4.9, None, 7), (8.88, None, 14)]

EASE = dict(lin=lambda k: k, io=lambda k: k * k * (3 - 2 * k), out=lambda k: 1 - (1 - k) ** 3,
            run=lambda k: k * k * (3 - 2 * k) * .4 + k * .6)
EASE["in"] = lambda k: k * k


def state(track, t):
    t %= T
    for i in range(len(track) - 1):
        if track[i][0] <= t <= track[i + 1][0]:
            break
    k0, k1 = track[i], track[i + 1]
    raw = (t - k0[0]) / max(1e-6, k1[0] - k0[0])
    e = EASE[k1[5]](raw)
    p0, p1 = POSE[k0[1]], POSE[k1[1]]
    lerp = lambda a, b: tuple(x + (y - x) * e for x, y in zip(a, b)) if isinstance(a, tuple) else a + (b - a) * e
    p = {n: lerp(p0[n], p1[n]) for n in p0}
    x = lerp(k0[2], k1[2])
    if k1[5] in ("out", "in") and k0[3] != k1[3]:
        # gravity: fast leaving the ground, fast hitting it
        g = 1 - (1 - raw) ** 2 if k1[3] > k0[3] else raw ** 2
        y = k0[3] + (k1[3] - k0[3]) * g
    else:
        y = lerp(k0[3], k1[3])
    p["rot"] = lerp(k0[6] if len(k0) > 6 else 0, k1[6] if len(k1) > 6 else 0)
    face = k0[4] if e < .5 else k1[4]
    if k1[5] == "run":
        w = min(1, raw * 6, (1 - raw) * 6)
        ph = abs(x - k0[2]) / 92 * 2 * math.pi
        foot = lambda a: (math.cos(a) * 31 - 4, max(0, -math.sin(a)) * 22 + 1)
        run = dict(hip=48 + 3 * abs(math.sin(ph)), lean=30, ff=foot(ph), bf=foot(ph + math.pi),
                   fh=(-math.cos(ph) * 20 + 6, -24 + 9 * max(0, -math.cos(ph))),
                   bh=(math.cos(ph) * 20 + 6, -24 + 9 * max(0, math.cos(ph))), head=-8)
        for n, v in run.items():
            p[n] = tuple(a + (b - a) * w for a, b in zip(p[n], v)) if isinstance(v, tuple) else p[n] + (v - p[n]) * w
    if k0[3] == 0 and k1[3] == 0:            # breathing; period divides the loop
        b = math.sin(2 * math.pi * t * 13 / T)
        p["hip"] += b * 1.2
        p["fh"] = (p["fh"][0], p["fh"][1] + b)
    return p, x, y, face


def ik(a, b, l1, l2, bend):
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = math.hypot(dx, dy) or 1e-6
    r = min(d, l1 + l2 - .3)
    b = (a[0] + dx / d * r, a[1] + dy / d * r)
    r = max(r, abs(l1 - l2) + .3)
    c = clamp((l1 * l1 + r * r - l2 * l2) / (2 * l1 * r), -1, 1)
    g = math.atan2(dy, dx) + bend * math.acos(c)
    return (a[0] + l1 * math.cos(g), a[1] + l1 * math.sin(g)), b


def skeleton(track, t):
    """Joint positions in canvas pixels."""
    p, x, y, face = state(track, t)
    hip = (0, p["hip"])
    l = math.radians(p["lean"])
    neck = (hip[0] + 41 * math.sin(l), hip[1] + 41 * math.cos(l))
    h = math.radians(p["lean"] * .55 + p["head"])
    head = (neck[0] + 17 * math.sin(h), neck[1] + 17 * math.cos(h))
    sh = (neck[0] - 3 * math.sin(l), neck[1] - 3 * math.cos(l))
    j = dict(hip=hip, neck=neck, head=head, sh=sh)
    for n in ("fh", "bh"):
        j[n + "j"], j[n] = ik(sh, (sh[0] + p[n][0], sh[1] + p[n][1]), 22, 22, -1)
    for n in ("ff", "bf"):
        j[n + "j"], j[n] = ik(hip, p[n], 28, 28, 1)
    r = math.radians(-p["rot"])
    c, s = math.cos(r), math.sin(r)
    pivot = (0, p["hip"] + 8)
    out = {}
    for n, (a, b) in j.items():
        a, b = a - pivot[0], b - pivot[1]
        a, b = a * c + b * s, -a * s + b * c
        out[n] = (x + (a + pivot[0]) * face, FLOOR - 5 - (b + pivot[1] + y))
    return out


S = lambda *v: [q * SS for q in v]


def capsule(d, pts, w, col):
    d.line([(px * SS, py * SS) for px, py in pts], fill=col, width=round(w * SS), joint="curve")
    for px, py in pts:
        r = w / 2
        d.ellipse(S(px - r, py - r, px + r, py + r), fill=col)


def fighter(d, j, col, bg):
    for grow, c in ((6, bg), (0, col)):
        w = 8.5 + grow
        capsule(d, [j["sh"], j["bhj"], j["bh"]], w - 1, c)
        capsule(d, [j["hip"], j["bfj"], j["bf"]], w - .5, c)
        capsule(d, [j["hip"], j["neck"]], w + .5, c)
        capsule(d, [j["hip"], j["ffj"], j["ff"]], w - .5, c)
        r = 13.5 + grow / 2
        hx, hy = j["head"]
        d.ellipse(S(hx - r, hy - r, hx + r, hy + r), fill=c)
        capsule(d, [j["sh"], j["fhj"], j["fh"]], w - 1, c)
        for n in ("fh", "bh"):
            r = 5.6 + grow / 2
            d.ellipse(S(j[n][0] - r, j[n][1] - r, j[n][0] + r, j[n][1] + r), fill=c)


def trail(d, track, spec, t, col, bg):
    for t0, t1, limb in spec:
        if not t0 <= t <= t1 + .1:
            continue
        n, span = 16, .18
        for i in range(n):
            u0, u1 = t - span * (1 - i / n), t - span * (1 - (i + 1) / n)
            u0, u1 = clamp(u0, t0, t1), clamp(u1, t0, t1)
            if u1 - u0 < 1e-4:
                continue
            k = (i + 1) / n
            capsule(d, [skeleton(track, u0)[limb], skeleton(track, u1)[limb]], 2 + 15 * k, mix(bg, col, .1 + .55 * k))


# ---------------------------------------------------------------- profile furniture
COLS, ROWS, PITCH, CELL = 59, 7, 15.4, 11.6
GX, GY = (W - (COLS * PITCH - (PITCH - CELL))) / 2, FLOOR + 12
rnd = random.Random(7)
LEVEL = [[max(0, rnd.choice([0, 0, 0, 0, 0, 1, 1, 2, 3]) - (rnd.random() < .3)) for _ in range(ROWS)] for _ in range(COLS)]
POPPED = {}
for pt, px, pr, pn in POP:
    near = [(c, r) for c in range(COLS) for r in range(4) if abs(GX + c * PITCH + 6 - px) < pr and (c, r) not in POPPED]
    for cr in rnd.sample(near, pn):
        cx = GX + cr[0] * PITCH + 6
        POPPED[cr] = (pt, (cx - px) * 2.4 + rnd.uniform(-50, 50), rnd.uniform(230, 430), rnd.uniform(-500, 500))


def ripple(x, y, t):
    off = lit = 0
    for t0, hx, _, pw in HITS:
        d = math.hypot(x - hx, (y - FLOOR) * 1.2)
        tau = (t - t0) % T - d / 620
        if 0 < tau < 2.6:
            fall = math.exp(-d / (95 + 130 * pw))
            off -= 15 * pw * fall * math.exp(-tau * 5.5) * math.sin(tau * 17)
            lit += 1.5 * pw ** .6 * math.exp(-d / (38 + 90 * pw)) * min(1, tau * 9) * math.exp(-tau * 2.3)
    return off, clamp(lit)


def square(d, cx, cy, s, ang, col):
    if abs(ang) < .5:
        d.rounded_rectangle(S(cx - s / 2, cy - s / 2, cx + s / 2, cy + s / 2), radius=2.4 * SS, fill=col)
        return
    q = math.radians(ang)
    d.polygon([((cx + s * .707 * math.cos(q + a)) * SS, (cy + s * .707 * math.sin(q + a)) * SS)
               for a in (math.pi / 4, 3 * math.pi / 4, 5 * math.pi / 4, 7 * math.pi / 4)], fill=col)


def title(img, t, th):
    font = ImageFont.truetype(FONT, 104 * SS)
    text, track_ = "PayPay", 2
    widths = [font.getlength(c) / SS + track_ for c in text]
    x = (W - sum(widths)) / 2
    base = 108
    for i, ch in enumerate(text):
        off = ang = 0
        for t0, which, amp in LETTER_HITS:
            tau = (t - t0) % T - (0 if which is not None else abs(i - 2.5) * .035)
            if (which is None or which == i) and 0 < tau < 2.4:
                off -= amp * math.exp(-tau * 3.6) * math.sin(tau * 11)
                ang += amp * .42 * math.exp(-tau * 3) * math.sin(tau * 9) * (1 if i % 2 else -1)
        col = rgb(th["fg"] if i < 3 else th["a"])
        size = 190 * SS
        g = Image.new("L", (size, size), 0)
        ImageDraw.Draw(g).text((size / 2, size / 2 + 36 * SS), ch, font=font, fill=255, anchor="ms")
        if abs(ang) > .05:
            g = g.rotate(ang, Image.BICUBIC)
        img.paste(col, (round((x + widths[i] / 2) * SS - size / 2), round((base - 36 + off) * SS - size / 2)), g)
        x += widths[i]


def frame(args):
    t, name = args
    th = THEMES[name]
    bg, ca, cb, dust = (rgb(th[k]) for k in ("bg", "a", "b", "dust"))
    cells = [rgb(c) for c in th["cells"]]
    img = Image.new("RGB", (W * SS, H * SS), bg)
    d = ImageDraw.Draw(img)
    title(img, t, th)

    # floor: the edge of the contribution graph, bending with the shockwaves
    pts = [(x, FLOOR + ripple(x, FLOOR, t)[0] * .55) for x in range(int(GX) - 8, W - int(GX) + 9, 6)]
    capsule(d, pts, 2.4, rgb(th["line"]))

    loose = []
    for c in range(COLS):
        for r in range(ROWS):
            cx, cy = GX + c * PITCH + CELL / 2, GY + r * PITCH + CELL / 2
            off, lit = ripple(cx, cy, t)
            base = cells[LEVEL[c][r]]
            col = mix(base, cells[4], lit)
            s = CELL
            if (c, r) in POPPED:
                t0, vx, vy, spin = POPPED[c, r]
                tau = (t - t0) % T
                if tau < 1.5:
                    fx, fy = cx + vx * tau, cy - vy * tau + 520 * tau * tau
                    if fy < H + 20:
                        loose.append((fx, fy, CELL * clamp(1.5 - tau, 0, .5) * 2, spin * tau, cells[3 + (c + r) % 2]))
                k = clamp((tau - 1.15) / .3)
                s = CELL * (1 + 2.2 * (k - 1) ** 3 + 1.2 * (k - 1) ** 2) if k < 1 else CELL
                if tau < 1.15:
                    square(d, cx, cy, CELL, 0, mix(bg, cells[0], .45))
                    continue
            square(d, cx, cy + off, s, 0, col)

    for t0, x, way in DUST:
        tau = (t - t0) % T
        if tau < .55:
            q = random.Random(t0 * 99 + x)
            for i in range(5):
                k, v = tau / .55, q.uniform(25, 85)
                r = q.uniform(3, 7) * (1 - k) ** .8
                px, py = x + way * v * (1 - (1 - k) ** 2), FLOOR - 5 - q.uniform(4, 24) * (1 - (1 - k) ** 2)
                d.ellipse(S(px - r, py - r, px + r, py + r), fill=mix(dust, bg, .35 + .5 * k))

    trail(d, A, TRAILS["A"], t, ca, bg)
    trail(d, B, TRAILS["B"], t, cb, bg)
    b_front = any(a <= t <= b for a, b in ((1.6, 2.5), (2.93, 3.2), (6.1, 6.6), (7.9, 8.1)))
    order = [(A, ca), (B, cb)] if b_front else [(B, cb), (A, ca)]
    for tr, col in order:
        fighter(d, skeleton(tr, t), col, bg)

    for args_ in loose:
        square(d, *args_)

    for t0, x, h, pw in HITS:            # sparks: small lines only, no screen flash
        tau = (t - t0) % T
        if h and tau < .24:
            k = tau / .24
            q = random.Random(t0 * 31)
            n = 7 + int(pw * 4)
            for i in range(n):
                a = 2 * math.pi * (i + q.uniform(-.3, .3)) / n
                reach = (20 + 26 * pw) * q.uniform(.7, 1.2)
                r1, r0 = 8 + reach * (1 - (1 - k) ** 3), 8 + reach * k
                y = FLOOR - h
                capsule(d, [(x + math.cos(a) * r0, y + math.sin(a) * r0), (x + math.cos(a) * r1, y + math.sin(a) * r1)],
                        3.4 * (1 - k) + .6, rgb(th["a"]) if i % 2 else rgb(th["fg"]))
    return img.resize((W, H), Image.LANCZOS)


def main():
    names = [a for a in sys.argv[1:] if a in THEMES] or list(THEMES)
    if "--sheet" in sys.argv:
        i = sys.argv.index("--sheet")
        out, t0, t1, n = sys.argv[i + 1], float(sys.argv[i + 2]), float(sys.argv[i + 3]), int(sys.argv[i + 4])
        with Pool() as pool:
            fs = pool.map(frame, [(t0 + (t1 - t0) * k / (n - 1), names[0]) for k in range(n)])
        cols = 3
        sheet = Image.new("RGB", (cols * 660, -(-n // cols) * 290))
        for k, f in enumerate(fs):
            f = f.resize((656, 278))
            ImageDraw.Draw(f).text((6, 6), f"{t0 + (t1 - t0) * k / (n - 1):.2f}", fill="red")
            sheet.paste(f, (k % cols * 660, k // cols * 290))
        sheet.save(out)
        return
    for name in names:
        out = os.path.join(ROOT, "assets", f"fight-{name}.gif")
        cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
               "-i", "-", "-filter_complex",
               "split[a][b];[a]palettegen=max_colors=64:stats_mode=full:reserve_transparent=1[p];"
               "[b][p]paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", out]
        ff = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        with Pool() as pool:
            for f in pool.imap(frame, [(k / FPS, name) for k in range(round(T * FPS))], 4):
                ff.stdin.write(f.tobytes())
        ff.stdin.close()
        if ff.wait():
            sys.exit("ffmpeg failed")
        print(out, os.path.getsize(out) // 1024, "KB")


if __name__ == "__main__":
    main()
