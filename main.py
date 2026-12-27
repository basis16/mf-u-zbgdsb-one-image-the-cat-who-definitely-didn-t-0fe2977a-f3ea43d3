#!/usr/bin/env python3
"""One image: the cat who definitely didn't touch the sofa.

Pure-stdlib procedural illustration.  A small signed-distance rasteriser
(rounded rectangles, ellipses, polygons, thick strokes) draws the scene
with one-pixel anti-aliasing, then a hand-written PNG encoder (zlib +
struct only) writes a 1024x1024 RGB PNG to /output/entry.png.

The joke is staged for thumbnail reading: a big orange cat sits bolt
upright beside the sofa, one paw raised as if swearing an oath, huge
round eyes gazing up and away -- while the seat cushion beside it bears
a cat-shaped dent, three white claw slashes tear the armrest open with
stuffing spilling out, a cushion lies toppled on the rug, and orange
fur is absolutely everywhere.
"""

import math
import os
import struct
import sys
import zlib

W = H = 1024

# ---------------------------------------------------------------- palette
INK = (58, 40, 34)          # warm dark-brown outline
WALL_TOP = (250, 238, 214)
WALL_BOT = (243, 219, 182)
FLOOR = (196, 143, 96)
FLOOR_DARK = (172, 120, 76)
RUG = (214, 96, 84)
RUG_RING = (238, 196, 150)
SOFA = (38, 128, 128)       # teal
SOFA_LIGHT = (62, 156, 150)
SOFA_DARK = (27, 99, 103)
SOFA_DEEP = (20, 78, 84)
CUSHION = (240, 178, 84)    # mustard throw cushion
CUSHION_DARK = (214, 148, 58)
CAT = (244, 145, 52)        # orange tabby
CAT_LIGHT = (252, 183, 106)
CAT_DARK = (203, 105, 32)
CREAM = (255, 244, 222)
WHITE = (255, 252, 246)
PINK = (244, 141, 148)
STUFFING = (255, 248, 232)
WOOD = (122, 79, 48)


def clamp(v, lo=0, hi=255):
    return lo if v < lo else hi if v > hi else int(v)


class Canvas:
    """RGB pixel buffer with alpha-blended SDF primitives."""

    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def blend(self, x, y, color, a):
        if a <= 0.0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        if a > 1.0:
            a = 1.0
        i = (y * self.w + x) * 3
        inv = 1.0 - a
        self.px[i] = clamp(color[0] * a + self.px[i] * inv)
        self.px[i + 1] = clamp(color[1] * a + self.px[i + 1] * inv)
        self.px[i + 2] = clamp(color[2] * a + self.px[i + 2] * inv)

    def fill_all(self, color):
        self.px[:] = bytes(color) * (self.w * self.h)

    def vgradient(self, y0, y1, top, bottom):
        for y in range(max(0, y0), min(self.h, y1)):
            t = (y - y0) / max(1, y1 - y0)
            row = bytes(clamp(top[c] + (bottom[c] - top[c]) * t)
                        for c in range(3)) * self.w
            i = y * self.w * 3
            self.px[i:i + len(row)] = row

    def _sdf_fill(self, x0, y0, x1, y1, sdf, color, alpha=1.0):
        for y in range(max(0, int(y0)), min(self.h, int(y1) + 1)):
            for x in range(max(0, int(x0)), min(self.w, int(x1) + 1)):
                d = sdf(x + 0.5, y + 0.5)
                if d < 0.5:
                    self.blend(x, y, color, alpha * min(1.0, 0.5 - d))

    def rect(self, x, y, w, h, color, alpha=1.0):
        self.rrect(x, y, w, h, 0, color, alpha)

    def rrect(self, x, y, w, h, r, color, alpha=1.0):
        cx, cy = x + w / 2, y + h / 2
        hx, hy = w / 2 - r, h / 2 - r

        def sdf(px, py):
            dx = abs(px - cx) - hx
            dy = abs(py - cy) - hy
            ax, ay = max(dx, 0.0), max(dy, 0.0)
            return math.hypot(ax, ay) + min(max(dx, dy), 0.0) - r
        self._sdf_fill(x - 1, y - 1, x + w + 1, y + h + 1, sdf, color, alpha)

    def rrect_stroke(self, x, y, w, h, r, width, color, alpha=1.0):
        cx, cy = x + w / 2, y + h / 2
        hx, hy = w / 2 - r, h / 2 - r

        def sdf(px, py):
            dx = abs(px - cx) - hx
            dy = abs(py - cy) - hy
            ax, ay = max(dx, 0.0), max(dy, 0.0)
            base = math.hypot(ax, ay) + min(max(dx, dy), 0.0) - r
            return abs(base) - width / 2
        pad = width / 2 + 1
        self._sdf_fill(x - pad, y - pad, x + w + pad, y + h + pad,
                       sdf, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=1.0, rot=0.0):
        cosr, sinr = math.cos(rot), math.sin(rot)
        reach = max(rx, ry) + 2

        def sdf(px, py):
            dx, dy = px - cx, py - cy
            lx = dx * cosr + dy * sinr
            ly = -dx * sinr + dy * cosr
            k = math.hypot(lx / rx, ly / ry)
            return (k - 1.0) * min(rx, ry)
        self._sdf_fill(cx - reach, cy - reach, cx + reach, cy + reach,
                       sdf, color, alpha)

    def ellipse_stroke(self, cx, cy, rx, ry, width, color, alpha=1.0,
                       rot=0.0, arc=None):
        cosr, sinr = math.cos(rot), math.sin(rot)
        reach = max(rx, ry) + width + 2

        def sdf(px, py):
            dx, dy = px - cx, py - cy
            lx = dx * cosr + dy * sinr
            ly = -dx * sinr + dy * cosr
            if arc is not None:
                ang = math.atan2(ly / ry, lx / rx)
                lo, hi = arc
                if not (lo <= ang <= hi):
                    return 999.0
            k = math.hypot(lx / rx, ly / ry)
            return abs((k - 1.0) * min(rx, ry)) - width / 2
        self._sdf_fill(cx - reach, cy - reach, cx + reach, cy + reach,
                       sdf, color, alpha)

    def circle(self, cx, cy, r, color, alpha=1.0):
        self.ellipse(cx, cy, r, r, color, alpha)

    def polygon(self, pts, color, alpha=1.0):
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        n = len(pts)

        def inside(px, py):
            c = False
            j = n - 1
            for i in range(n):
                xi, yi = pts[i]
                xj, yj = pts[j]
                if (yi > py) != (yj > py) and \
                        px < (xj - xi) * (py - yi) / (yj - yi) + xi:
                    c = not c
                j = i
            return c

        for y in range(max(0, int(min(ys))), min(self.h, int(max(ys)) + 1)):
            for x in range(max(0, int(min(xs))),
                           min(self.w, int(max(xs)) + 1)):
                hits = sum(inside(x + ox, y + oy)
                           for ox in (0.25, 0.75) for oy in (0.25, 0.75))
                if hits:
                    self.blend(x, y, color, alpha * hits / 4.0)

    def line(self, x0, y0, x1, y1, width, color, alpha=1.0, round_caps=True):
        dx, dy = x1 - x0, y1 - y0
        length2 = dx * dx + dy * dy or 1.0
        pad = width / 2 + 2

        def sdf(px, py):
            t = ((px - x0) * dx + (py - y0) * dy) / length2
            if not round_caps:
                if t < 0.0 or t > 1.0:
                    return 999.0
            t = max(0.0, min(1.0, t))
            return math.hypot(px - (x0 + t * dx),
                              py - (y0 + t * dy)) - width / 2
        self._sdf_fill(min(x0, x1) - pad, min(y0, y1) - pad,
                       max(x0, x1) + pad, max(y0, y1) + pad,
                       sdf, color, alpha)

    def polyline(self, pts, width, color, alpha=1.0):
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            self.line(x0, y0, x1, y1, width, color, alpha)

    def speckles(self, x, y, w, h, color, count, seed, alpha=0.35, size=2.2):
        """Deterministic fabric / fur speckle inside a box."""
        state = seed & 0x7FFFFFFF
        for _ in range(count):
            state = (state * 1103515245 + 12345) & 0x7FFFFFFF
            fx = (state >> 8) / 8388608.0
            state = (state * 1103515245 + 12345) & 0x7FFFFFFF
            fy = (state >> 8) / 8388608.0
            self.ellipse(x + fx * w, y + fy * h, size, size * 0.55,
                         color, alpha)


# ------------------------------------------------------------------- scene
def draw_room(c):
    c.vgradient(0, 800, WALL_TOP, WALL_BOT)
    # skirting + floor with planks
    c.rect(0, 782, W, 18, (232, 205, 168))
    c.vgradient(800, H, FLOOR, FLOOR_DARK)
    for i, y in enumerate(range(846, H, 46)):
        c.line(0, y, W, y, 3, FLOOR_DARK, 0.55)
    for x in range(60, W, 210):
        c.line(x, 800, x - 46, H, 3, FLOOR_DARK, 0.4)
    # crooked picture frame (someone brushed past it...)
    cx, cy = 300, 168
    pts = []
    for dx, dy in ((-118, -84), (118, -84), (118, 84), (-118, 84)):
        a = math.radians(-6)
        pts.append((cx + dx * math.cos(a) - dy * math.sin(a),
                    cy + dx * math.sin(a) + dy * math.cos(a)))
    c.polygon(pts, WOOD)
    inner = [(cx + (x - cx) * 0.86, cy + (y - cy) * 0.82) for x, y in pts]
    c.polygon(inner, (196, 226, 224))
    c.circle(cx - 44, cy - 26, 24, CUSHION)                    # painted sun
    c.polygon([(cx - 96, cy + 56), (cx - 30, cy - 8), (cx + 22, cy + 56)],
              SOFA)
    c.polygon([(cx - 8, cy + 56), (cx + 52, cy - 22), (cx + 98, cy + 56)],
              SOFA_DARK)
    # round rug under sofa + cat
    c.ellipse(512, 912, 470, 96, RUG)
    c.ellipse_stroke(512, 912, 470, 96, 10, RUG_RING, 0.9)
    c.ellipse_stroke(512, 912, 372, 68, 6, RUG_RING, 0.55)


def draw_sofa(c):
    # soft shadow
    c.ellipse(392, 866, 348, 44, (120, 66, 44), 0.35)
    # legs
    for x in (128, 612):
        c.polygon([(x, 796), (x + 30, 796), (x + 22, 856), (x + 6, 856)],
                  WOOD)
    # backrest
    c.rrect(84, 318, 616, 300, 64, INK)
    c.rrect(92, 326, 600, 284, 58, SOFA)
    c.rrect(92, 326, 600, 90, 58, SOFA_LIGHT, 0.55)
    # two back cushions
    for x in (126, 398):
        c.rrect(x, 356, 256, 218, 42, SOFA_DARK)
        c.rrect(x + 8, 364, 240, 202, 38, SOFA_LIGHT)
        c.rrect(x + 8, 364, 240, 66, 38, (88, 178, 168), 0.7)
        c.circle(x + 128, 468, 9, SOFA_DEEP)                   # button
    # seat base
    c.rrect(84, 588, 616, 222, 48, INK)
    c.rrect(92, 596, 600, 206, 42, SOFA_DARK)
    # seat cushions
    for x in (126, 398):
        c.rrect(x, 576, 256, 128, 34, SOFA_DEEP)
        c.rrect(x + 6, 582, 244, 116, 30, SOFA)
        c.rrect(x + 6, 582, 244, 40, 30, SOFA_LIGHT, 0.8)
    # armrests (right one, nearest the cat, takes the damage)
    for x in (64, 652):
        c.rrect(x, 470, 104, 336, 48, INK)
        c.rrect(x + 8, 478, 88, 320, 42, SOFA)
        c.ellipse(x + 52, 512, 44, 34, SOFA_LIGHT)
        c.rrect(x + 8, 700, 88, 98, 42, SOFA_DARK, 0.55)
    c.speckles(110, 340, 560, 430, SOFA_DEEP, 260, 1234567, 0.16, 2.4)
    c.speckles(110, 340, 560, 430, (140, 210, 198), 200, 7654321, 0.14, 2.0)


def draw_evidence(c):
    """Everything the cushion is saying."""
    # --- cat-shaped dent pressed into the right seat cushion
    dent = SOFA_DEEP
    c.ellipse(520, 648, 86, 40, dent, 0.85)                    # body hollow
    c.ellipse(592, 612, 40, 34, dent, 0.85)                    # head hollow
    c.polygon([(566, 592), (562, 560), (588, 580)], dent)      # ear dents
    c.polygon([(600, 578), (622, 556), (624, 590)], dent)
    c.ellipse_stroke(520, 648, 86, 40, 5, (16, 62, 68), 0.8)
    c.ellipse(512, 640, 62, 26, (24, 88, 94), 0.9)
    # fur left in the dent
    for i in range(26):
        a = i * 2.39996                                        # golden angle
        r = 8 + (i % 7) * 10
        x, y = 525 + math.cos(a) * r * 1.5, 642 + math.sin(a) * r * 0.55
        c.line(x, y, x + 13, y - 4, 4.5, CAT_LIGHT, 0.95)
        c.line(x + 3, y + 5, x + 15, y + 2, 3.5, CAT, 0.9)

    # --- claw slashes tearing the sofa front open, stuffing spilling:
    #     the big empty front panel is the evidence board
    for i in range(4):
        x0, y0 = 448 + i * 48, 718 + (i % 2) * 10
        slash = [(x0, y0), (x0 + 11, y0 + 4), (x0 + 30, y0 + 82),
                 (x0 + 18, y0 + 84)]
        c.polygon([(x + 3, y + 3) for x, y in slash], INK, 0.5)
        c.polygon(slash, (214, 242, 232), 0.97)
        # stuffing peeking out of the lower half of each tear
        c.ellipse(x0 + 17, y0 + 58, 10, 13, STUFFING, 0.95, rot=0.25)
        c.ellipse(x0 + 13, y0 + 50, 6, 8, WHITE, 0.95, rot=0.25)
    # a few small puffs that escaped onto the sofa front
    for cx, cy, r in ((500, 800, 10), (556, 796, 9), (612, 802, 8)):
        c.circle(cx, cy, r, INK, 0.75)
        c.circle(cx, cy - 2, r - 3, STUFFING)
    # --- two more slashes on the right armrest, nearest the cat
    for i, off in enumerate((0, 26)):
        x0, y0 = 666 + off, 548 + (i % 2) * 12
        slash = [(x0, y0), (x0 + 9, y0 + 3), (x0 + 22, y0 + 92),
                 (x0 + 13, y0 + 94)]
        c.polygon([(x + 2, y + 2) for x, y in slash], INK, 0.45)
        c.polygon(slash, (214, 242, 232), 0.97)
    # stuffing puffs bursting from the armrest tears
    for cx, cy, r in ((682, 600, 16), (696, 648, 14), (678, 692, 12)):
        c.circle(cx, cy, r, INK, 0.85)
        c.circle(cx, cy - 3, r - 4, STUFFING)
        c.circle(cx - r * 0.35, cy - r * 0.3, r * 0.42, WHITE)
    # loose threads
    for x, y, dx, dy in ((700, 690, 26, 40), (676, 640, -20, 44),
                         (728, 620, 30, 30)):
        c.polyline([(x, y), (x + dx * 0.5, y + dy * 0.6), (x + dx, y + dy)],
                   3.5, CREAM, 0.95)

    # --- scratches across the left back cushion too (thorough work):
    #     tapered diagonal slashes, all leaning the same guilty way
    for i in range(4):
        x0, y0 = 176 + i * 38, 402 + (i % 2) * 14
        slash = [(x0, y0), (x0 + 9, y0 + 4), (x0 + 34, y0 + 96),
                 (x0 + 26, y0 + 100)]
        c.polygon([(x + 2, y + 2) for x, y in slash], INK, 0.45)
        c.polygon(slash, (214, 242, 232), 0.95)

    # --- toppled throw cushion on the rug, stuffing escaping
    c.ellipse(560, 918, 128, 26, (120, 66, 44), 0.35)
    pts = [(448, 884), (600, 852), (668, 902), (612, 956), (470, 952),
           (430, 918)]
    c.polygon([(x, y + 14) for x, y in pts], CUSHION_DARK)    # thickness
    c.polygon([(x, y + 7) for x, y in pts], INK)
    c.polygon(pts, CUSHION)
    c.polygon([(470, 888), (596, 862), (640, 900), (590, 934), (486, 932),
               (456, 912)], CUSHION_DARK, 0.45)
    piping = [(462, 890), (598, 864), (652, 902), (604, 944), (478, 942),
              (444, 916), (462, 890)]
    c.polyline(piping, 5, CUSHION_DARK, 0.9)
    c.circle(548, 904, 10, CUSHION_DARK)
    for cx, cy, r in ((612, 868, 16), (634, 886, 13), (592, 856, 11)):
        c.circle(cx, cy, r, INK, 0.8)
        c.circle(cx, cy - 2, r - 3, STUFFING)
        c.circle(cx - 4, cy - 5, r * 0.4, WHITE)
    for i in range(3):                                         # claw marks
        x0, y0 = 492 + i * 34, 880 + (i % 2) * 8
        slash = [(x0, y0), (x0 + 8, y0 + 3), (x0 + 26, y0 + 54),
                 (x0 + 19, y0 + 57)]
        c.polygon([(x + 2, y + 2) for x, y in slash], INK, 0.4)
        c.polygon(slash, CREAM, 0.95)

    # --- orange fur: on the sofa, the rug, drifting in the air
    fur_spots = [(180, 600), (300, 618), (430, 596), (250, 540), (470, 520),
                 (150, 470), (610, 470), (350, 690), (210, 730), (640, 760),
                 (120, 880), (300, 920), (720, 900), (860, 940), (940, 860),
                 (780, 820), (420, 850), (90, 700)]
    for i, (x, y) in enumerate(fur_spots):
        for k in range(3):
            c.line(x + k * 7, y + (k % 2) * 5, x + k * 7 + 15,
                   y - 5 + (k % 2) * 5, 4.5, CAT_LIGHT if k else CAT, 0.95)
    for x, y in ((640, 420), (700, 360), (590, 300), (760, 470)):
        c.line(x, y, x + 20, y - 8, 5, CAT_LIGHT, 0.9)         # airborne
        c.line(x + 4, y + 8, x + 22, y + 2, 4, CAT, 0.85)


def draw_cat(c):
    """Bolt upright beside the sofa, swearing it never touched a thing."""
    cx = 836
    c.ellipse(cx + 6, 920, 128, 30, (120, 66, 44), 0.4)       # shadow
    # haunches + body (sitting, chest out, dignity intact)
    c.ellipse(cx, 796, 112, 122, INK)
    c.ellipse(cx, 790, 104, 116, CAT)
    c.ellipse(cx, 678, 66, 52, CAT)                           # neck
    c.ellipse(cx - 78, 838, 44, 62, CAT, 1.0, rot=0.35)        # haunches
    c.ellipse(cx + 78, 838, 44, 62, CAT, 1.0, rot=-0.35)
    c.ellipse(cx - 78, 838, 44, 62, INK, 0.0, rot=0.35)
    c.ellipse(cx, 822, 58, 84, CREAM)                          # chest bib
    for i, y in enumerate((724, 762, 800)):                    # flank stripes
        c.line(cx - 96, y, cx - 66, y + 10, 10, CAT_DARK, 0.85)
        c.line(cx + 96, y, cx + 66, y + 10, 10, CAT_DARK, 0.85)
    # tail wrapped around the front in a smooth arc, tip beside the paws
    arc = (math.radians(4), math.radians(176))
    c.ellipse_stroke(cx, 868, 124, 56, 36, INK, 1.0, arc=arc)
    c.ellipse_stroke(cx, 868, 124, 56, 27, CAT, 1.0, arc=arc)
    for a_deg in (24, 52, 82, 112, 142):
        a = math.radians(a_deg)
        x, y = cx + math.cos(a) * 124, 868 + math.sin(a) * 56
        c.line(x - 5, y - 11, x + 5, y + 11, 9, CAT_DARK, 0.85)
    c.circle(cx - 124, 872, 15, INK)
    c.circle(cx - 124, 871, 12, CAT)
    # front legs planted together, very proper
    for dx in (-30, 30):
        c.rrect(cx + dx - 21, 792, 42, 116, 20, INK)
        c.rrect(cx + dx - 16, 790, 32, 114, 16, CAT_LIGHT)
        c.ellipse(cx + dx, 906, 30, 17, INK)
        c.ellipse(cx + dx, 903, 26, 14, CREAM)
        for t in (-9, 0, 9):
            c.line(cx + dx + t, 894, cx + dx + t, 906, 3.5, INK, 0.7)
    # raised paw, mid-oath: "I swear on my nine lives"
    c.line(cx - 82, 716, cx - 128, 612, 52, INK)
    c.line(cx - 82, 716, cx - 128, 612, 42, CAT)
    c.line(cx - 104, 664, cx - 82, 676, 10, CAT_DARK, 0.85)
    c.circle(cx - 132, 596, 40, INK)
    c.circle(cx - 132, 594, 35, CAT_LIGHT)
    c.ellipse(cx - 132, 606, 17, 13, PINK)                     # main pad
    for dx, dy in ((-24, -16), (-8, -26), (10, -26), (25, -14)):
        c.ellipse(cx - 132 + dx, 594 + dy, 8, 10, PINK)        # toe beans
    # ears, pricked with indignation
    for sgn in (-1, 1):
        ex = cx + sgn * 78
        c.polygon([(ex - 44, 486), (ex + sgn * 6, 372), (ex + 46, 470)],
                  INK)
        c.polygon([(ex - 34, 478), (ex + sgn * 4, 388), (ex + 36, 466)],
                  CAT)
        c.polygon([(ex - 16, 464), (ex + sgn * 3, 408), (ex + 20, 458)],
                  PINK)
    # head
    c.ellipse(cx, 552, 122, 108, INK)
    c.ellipse(cx, 546, 115, 102, CAT)
    c.ellipse(cx, 596, 76, 56, CAT_LIGHT, 0.85)                # muzzle glow
    for dx in (-38, 0, 38):                                    # forehead 'M'
        c.line(cx + dx, 462, cx + dx * 0.8, 500, 10, CAT_DARK, 0.9)
    for sgn in (-1, 1):                                        # cheek stripes
        c.line(cx + sgn * 108, 566, cx + sgn * 78, 576, 9, CAT_DARK, 0.8)
        c.line(cx + sgn * 104, 600, cx + sgn * 76, 604, 9, CAT_DARK, 0.8)
    # --- the face of complete innocence: huge round eyes, gazing up and
    #     away from the evidence, brows raised, tiny 'o' of surprise
    for sgn in (-1, 1):
        ex = cx + sgn * 48
        c.ellipse(ex, 540, 34, 40, WHITE)                      # sclera
        c.ellipse_stroke(ex, 540, 34, 40, 5, INK, 0.9)
        c.circle(ex - 10, 524, 19, (52, 96, 60))               # iris, up-left
        c.circle(ex - 10, 524, 10, INK)                        # pupil
        c.circle(ex - 17, 515, 6.5, WHITE)                     # sparkle
        c.circle(ex - 3, 533, 3.2, WHITE)
        # raised innocent brow
        c.ellipse_stroke(ex, 492, 30, 16, 7, CAT_DARK, 0.95,
                         arc=(math.radians(200), math.radians(340)))
    # nose + small round mouth, mid-denial
    c.polygon([(cx - 13, 592), (cx + 13, 592), (cx, 608)], PINK)
    c.ellipse_stroke(cx, 592, 14, 10, 3.5, INK, 0.6,
                     arc=(math.radians(15), math.radians(165)))
    c.circle(cx, 632, 13, INK)
    c.circle(cx, 632, 9, (146, 62, 58))
    c.ellipse(cx, 637, 5.5, 4, PINK)
    # blush of pure virtue
    c.ellipse(cx - 88, 606, 22, 13, PINK, 0.55)
    c.ellipse(cx + 88, 606, 22, 13, PINK, 0.55)
    # whiskers, immaculate
    for sgn in (-1, 1):
        for dy, tilt in ((-14, -16), (0, -2), (14, 12)):
            c.line(cx + sgn * 34, 600 + dy, cx + sgn * 128, 600 + dy + tilt,
                   4, WHITE, 0.95)
    # a single tell-tale tuft of sofa stuffing stuck to one cheek
    for dx, dy, r in ((92, 630, 11), (102, 620, 8)):
        c.circle(cx + dx, dy, r, STUFFING)
        c.circle(cx + dx - 3, dy - 3, r * 0.45, WHITE)


def render():
    c = Canvas()
    draw_room(c)
    draw_sofa(c)
    draw_evidence(c)
    draw_cat(c)
    return c


# -------------------------------------------------------------- PNG writer
def _chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def encode_png(canvas):
    """RGB8 PNG, Sub-filtered rows, maximum zlib compression."""
    raw = bytearray()
    stride = canvas.w * 3
    for y in range(canvas.h):
        row = canvas.px[y * stride:(y + 1) * stride]
        raw.append(1)                                          # Sub filter
        for i, byte in enumerate(row):
            left = row[i - 3] if i >= 3 else 0
            raw.append((byte - left) & 0xFF)
    ihdr = struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", ihdr)
            + _chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + _chunk(b"IEND", b""))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        out = argv[0]
    elif os.environ.get("MAKEFUN_OUTPUT_DIR"):
        out = os.path.join(os.environ["MAKEFUN_OUTPUT_DIR"], "entry.png")
    else:
        out = "/output/entry.png"
    data = encode_png(render())
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(data)
    print(f"wrote {out}: {W}x{H} PNG, {len(data)} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
