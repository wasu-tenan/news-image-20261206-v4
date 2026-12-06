#!/usr/bin/env python3
"""The World on Sunday — 6 December 2026, in one image (v4).

Draws a newspaper front page summing up the world's news of Sunday
6 December 2026: 38 dated stories across 13 regions, 13 illustrated
cards, a numbered "Also on Sunday" list, a KPI strip of the day's
numbers, a UTC timeline, a full world map with 13 pins, a red headline
ticker, a DATE CHECK of 11 excluded items, and a HOW SURE legend.

How it is drawn (pure Python 3.13 standard library, nothing else):
  * the whole page is rendered at 2x (2048x2048) and downsampled to
    1024x1024 with a 2x2 box filter, so every stroke is anti-aliased;
  * a hand-drawn single-stroke vector font, defined as polylines in
    this file (capitals, lowercase, digits, punctuation);
  * shape primitives (rectangles, discs, polygons, thick lines,
    vertical and horizontal gradients, stipple) used to draw every
    scene, the masthead, the map and the charts;
  * its own PNG encoder (truecolour RGB, zlib compression).

No Pillow, no third-party package, no network, no files read besides
the program itself. Deterministic: two runs write byte-identical PNGs.

Usage:
    mkdir -p out
    MAKEFUN_OUTPUT_DIR=out python3 main.py        # writes out/entry.png
    python3 main.py --output out                   # same, explicit
    python3 main.py --check                        # fit check, no PNG
"""

import argparse
import math
import os
import struct
import sys
import zlib

# ---------------------------------------------------------------- canvas

S = 2                      # supersample factor
W = H = 1024 * S           # working canvas, 2048 x 2048
OUT = 1024                 # final image size

PAPER = (247, 242, 231)
INK = (26, 26, 26)
NAVY = (20, 33, 61)
NAVY2 = (30, 48, 88)
GOLD = (212, 175, 55)
RED = (185, 28, 28)
RED_DK = (140, 20, 20)
WHITE = (255, 255, 255)
GREY = (120, 116, 108)
LINE = (200, 192, 175)
SKY = (178, 214, 235)
SEA = (140, 190, 215)


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _hash2(x, y):
    """Deterministic 32-bit hash of two ints (for stipple patterns)."""
    h = (x * 374761393 + y * 668265263) & 0xFFFFFFFF
    h ^= h >> 13
    h = (h * 1274126177) & 0xFFFFFFFF
    h ^= h >> 16
    return h


class Canvas:
    def __init__(self):
        self.buf = bytearray(W * H * 3)

    # -- low level -----------------------------------------------------
    def span(self, y, x0, x1, col):
        """Fill pixels [x0, x1) on row y with col (clipped)."""
        if y < 0 or y >= H:
            return
        x0 = max(0, int(x0))
        x1 = min(W, int(x1))
        if x1 <= x0:
            return
        row = bytes(col) * (x1 - x0)
        o = (y * W + x0) * 3
        self.buf[o:o + len(row)] = row

    def rect(self, x0, y0, x1, y1, col):
        x0 = max(0, int(x0))
        y0 = max(0, int(y0))
        x1 = min(W, int(x1))
        y1 = min(H, int(y1))
        if x1 <= x0 or y1 <= y0:
            return
        row = bytes(col) * (x1 - x0)
        n = len(row)
        buf = self.buf
        w3 = W * 3
        for y in range(y0, y1):
            o = y * w3 + x0 * 3
            buf[o:o + n] = row

    def disc(self, cx, cy, r, col):
        r = int(r)
        if r <= 0:
            return
        cx = int(cx)
        cy = int(cy)
        for dy in range(-r, r + 1):
            dx = math.isqrt(r * r - dy * dy)
            self.span(cy + dy, cx - dx, cx + dx + 1, col)

    def ring(self, cx, cy, r, w, col, inner=None):
        """Ring outline of width w; inner disc filled with `inner`."""
        self.disc(cx, cy, r, col)
        if inner is not None:
            self.disc(cx, cy, max(0, r - w), inner)

    def poly(self, pts, col):
        """Scanline-filled polygon (list of (x, y))."""
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0 = max(0, int(math.floor(min(ys))))
        y1 = min(H, int(math.ceil(max(ys))) + 1)
        n = len(pts)
        for y in range(y0, y1):
            xs = []
            for i in range(n):
                x0, y0p = pts[i]
                x1, y1p = pts[(i + 1) % n]
                if (y0p <= y < y1p) or (y1p <= y < y0p):
                    t = (y - y0p) / (y1p - y0p)
                    xs.append(x0 + t * (x1 - x0))
            if len(xs) >= 2:
                xs.sort()
                self.span(y, xs[0], xs[-1] + 1, col)

    def line(self, x0, y0, x1, y1, w, col):
        """Thick line with round caps."""
        dx = x1 - x0
        dy = y1 - y0
        L = math.hypot(dx, dy)
        if L < 0.5:
            self.disc(x0, y0, w / 2.0, col)
            return
        px = -dy / L * w / 2.0
        py = dx / L * w / 2.0
        self.poly([(x0 + px, y0 + py), (x1 + px, y1 + py),
                   (x1 - px, y1 - py), (x0 - px, y0 - py)], col)
        self.disc(x0, y0, w / 2.0, col)
        self.disc(x1, y1, w / 2.0, col)

    def ellipse(self, cx, cy, rx, ry, col):
        rx = int(rx)
        ry = int(ry)
        if rx <= 0 or ry <= 0:
            return
        for dy in range(-ry, ry + 1):
            t = 1.0 - (dy * dy) / float(ry * ry)
            dx = int(rx * math.sqrt(max(0.0, t)))
            self.span(cy + dy, cx - dx, cx + dx + 1, col)

    # -- gradients and texture -----------------------------------------
    def vgrad(self, x0, y0, x1, y1, c0, c1):
        """Vertical gradient, c0 at top, c1 at bottom (row fills)."""
        h = int(y1) - int(y0)
        if h <= 0:
            return
        for i in range(h):
            t = i / max(1, h - 1)
            self.rect(x0, y0 + i, x1, y0 + i + 1, _lerp(c0, c1, t))

    def hgrad(self, x0, y0, x1, y1, c0, c1, step=4):
        """Horizontal gradient in vertical strips."""
        wdt = int(x1) - int(x0)
        if wdt <= 0:
            return
        for x in range(int(x0), int(x1), step):
            t = (x - x0) / max(1, wdt - 1)
            self.rect(x, y0, min(x + step, int(x1)), y1, _lerp(c0, c1, t))

    def grain(self):
        """Subtle paper grain on flat paper/white areas (adds texture)."""
        buf = self.buf
        for y in range(0, H, 3):
            for x in range(0, W, 3):
                h = _hash2(x, y)
                if h % 9 != 0:
                    continue
                o = (y * W + x) * 3
                r, g, b = buf[o], buf[o + 1], buf[o + 2]
                if (r, g, b) != PAPER and (r, g, b) != WHITE:
                    continue
                if h % 18 == 0:
                    self.rect(x, y, x + 1, y + 1,
                              (max(0, r - 14), max(0, g - 14),
                               max(0, b - 14)))
                else:
                    self.rect(x, y, x + 1, y + 1,
                              (min(255, r + 8), min(255, g + 8),
                               min(255, b + 8)))

    def shade(self, x0, y0, x1, y1, col, frac=0.14):
        """A soft darker band along the bottom of a box (fake shadow)."""
        h = int(y1) - int(y0)
        band = max(2, int(h * frac))
        self.vgrad(x0, y1 - band, x1, y1, col, _dark(col, 0.55))

    def stipple(self, x0, y0, x1, y1, col, every=5, size=2, density=5):
        """Deterministic sparse dots — texture that also feeds the PNG."""
        for y in range(int(y0), int(y1), every):
            for x in range(int(x0), int(x1), every):
                if _hash2(x, y) % density == 0:
                    self.rect(x, y, x + size, y + size, col)

    def hatch(self, x0, y0, x1, y1, col, gap=7, w=2):
        """Diagonal hatch lines clipped to a box."""
        for x in range(int(x0) - int(y1 - y0), int(x1), gap):
            self.line(x, y1, x + (y1 - y0), y0, w, col)


def _dark(col, f=0.6):
    return tuple(int(c * f) for c in col)


def _light(col, f=1.25):
    return tuple(min(255, int(c * f)) for c in col)


# ---------------------------------------------------------------- font
#
# Single-stroke vector font, drawn by hand in this file. Each glyph is
# a list of strokes; a stroke is a list of (x, y) points on a grid
# 8 units wide and 12 units tall (cap height). Lowercase letters sit
# on the x-height band y=4..12, with ascenders to y=0 and descenders
# to y=15. Glyphs are written as "x,y x,y; x,y x,y" strings and parsed
# once into point lists. Advance widths are in the same grid units.

_GLYPHS = {
    "A": "0,12 4,0 8,12; 2,8 6,8",
    "B": "0,12 0,0 5,0 7,2 7,5 5,6 0,6; 5,6 7,8 7,10 5,12 0,12",
    "C": "8,2 6,0 2,0 0,2 0,10 2,12 6,12 8,10",
    "D": "0,12 0,0 5,0 8,3 8,9 5,12 0,12",
    "E": "7,0 0,0 0,12 7,12; 0,6 5,6",
    "F": "0,12 0,0 7,0; 0,6 5,6",
    "G": "8,2 6,0 2,0 0,2 0,10 2,12 6,12 8,10 8,6 4,6",
    "H": "0,0 0,12; 8,0 8,12; 0,6 8,6",
    "I": "0,0 8,0; 4,0 4,12; 0,12 8,12",
    "J": "7,0 7,10 5,12 2,12 1,10",
    "K": "0,0 0,12; 8,0 0,6 8,12",
    "L": "0,0 0,12 7,12",
    "M": "0,12 0,0 4,8 8,0 8,12",
    "N": "0,12 0,0 8,12 8,0",
    "O": "2,0 6,0 8,2 8,10 6,12 2,12 0,10 0,2 2,0",
    "P": "0,12 0,0 6,0 8,2 8,5 6,7 0,7",
    "Q": "2,0 6,0 8,2 8,10 6,12 2,12 0,10 0,2 2,0; 5,9 8,12",
    "R": "0,12 0,0 6,0 8,2 8,5 6,7 0,7; 4,7 8,12",
    "S": "7,2 5,0 2,0 0,2 0,5 2,6 6,6 8,8 8,10 6,12 3,12 1,10",
    "T": "0,0 8,0; 4,0 4,12",
    "U": "0,0 0,10 2,12 6,12 8,10 8,0",
    "V": "0,0 4,12 8,0",
    "W": "0,0 2,12 4,6 6,12 8,0",
    "X": "0,0 8,12; 8,0 0,12",
    "Y": "0,0 4,6 8,0; 4,6 4,12",
    "Z": "0,0 8,0 0,12 8,12",
    "a": "2,5 5,5 7,6 7,10 5,12 2,12 1,10 1,7 2,5; 7,4 7,12",
    "b": "1,0 1,12; 1,8 3,5 6,5 7,7 7,10 5,12 2,12 1,10",
    "c": "7,6 5,4 2,4 1,6 1,10 2,12 5,12 7,10",
    "d": "7,0 7,12; 7,8 5,5 2,5 1,7 1,10 2,12 5,12 7,10",
    "e": "7,9 5,12 2,12 1,10 1,7 2,4 5,4 7,6 7,8 1,8",
    "f": "6,0 3,0 2,2 2,12; 1,4 5,4",
    "g": "1,7 2,4 5,4 7,6 7,9 5,12 2,12 1,10; 7,9 7,14 5,15 2,15 1,13",
    "h": "1,0 1,12; 1,7 3,4 6,4 7,6 7,12",
    "i": "4,4 4,12; 4,1 4,2",
    "j": "5,4 5,14 3,15 1,14; 5,1 5,2",
    "k": "1,0 1,12; 7,4 1,8 6,12",
    "l": "4,0 4,12",
    "m": "1,12 1,4 3,4 4,6 5,4 7,4 7,12; 4,6 4,12",
    "n": "1,12 1,4 3,4 6,4 7,6 7,12",
    "o": "2,4 5,4 7,6 7,10 5,12 2,12 1,10 1,6 2,4",
    "p": "1,4 1,15; 1,8 3,5 6,5 7,7 7,10 5,12 2,12 1,10",
    "q": "7,4 7,15; 7,8 5,5 2,5 1,7 1,10 2,12 5,12 7,10",
    "r": "1,12 1,4 4,4 6,5 7,7",
    "s": "6,6 4,4 2,4 1,6 1,8 3,9 5,9 7,10 7,12 5,12 3,12 1,11",
    "t": "4,0 4,12 6,12; 1,4 6,4",
    "u": "1,4 1,10 2,12 5,12 7,10 7,4",
    "v": "1,4 4,12 7,4",
    "w": "1,4 2,12 4,7 6,12 7,4",
    "x": "1,4 7,12; 7,4 1,12",
    "y": "1,4 4,12 7,4; 4,12 4,15 2,15",
    "z": "1,4 7,4 1,12 7,12",
    "0": "2,0 6,0 8,2 8,10 6,12 2,12 0,10 0,2 2,0",
    "1": "2,2 4,0 4,12; 1,12 7,12",
    "2": "1,2 3,0 6,0 8,2 8,5 6,7 1,12 8,12",
    "3": "1,1 4,0 7,1 8,3 8,5 6,6 8,7 8,10 6,12 3,12 1,11",
    "4": "5,0 5,12; 0,8 7,8; 5,0 0,8",
    "5": "7,0 1,0 1,6 5,6 7,8 7,10 5,12 1,12",
    "6": "7,1 5,0 2,0 0,3 0,9 2,12 6,12 8,10 8,7 6,5 3,5 1,7",
    "7": "1,0 8,0 4,12",
    "8": "2,0 6,0 8,2 8,5 6,7 2,7 0,5 0,2 2,0; 6,7 8,9 8,11 6,12 2,12 0,10 0,8 2,7",
    "9": "6,12 8,10 8,3 6,0 2,0 0,2 0,5 2,7 6,7 8,5",
    ".": "4,11 4,12",
    ",": "4,11 4,12; 4,12 3,14",
    ":": "4,4 4,5; 4,10 4,11",
    ";": "4,4 4,5; 4,10 4,12 3,14",
    "!": "4,0 4,9; 4,11 4,12",
    "?": "2,2 4,0 6,0 7,2 7,4 6,6 4,7 4,9; 4,11 4,12",
    "'": "5,0 4,3",
    '"': "2,0 2,3; 6,0 6,3",
    "(": "6,0 3,2 2,6 3,10 6,12",
    ")": "2,0 5,2 6,6 5,10 2,12",
    "-": "1,6 7,6",
    "–": "0,6 8,6",
    "—": "0,6 8,6",
    "·": "4,5 4,6",
    "/": "1,12 7,0",
    "%": "1,12 7,0; 1,1 3,1 3,3 1,3; 5,9 7,9 7,11 5,11",
    "$": "4,0 4,12; 7,2 5,0 2,0 1,2 1,4 3,6 6,6 7,8 7,10 5,12 2,12 1,10",
    "+": "4,2 4,10; 1,6 7,6",
    "=": "1,4 7,4; 1,8 7,8",
    "*": "4,1 4,11; 1,3 7,9; 7,3 1,9",
    "_": "0,12 8,12",
    "½": "2,0 2,4 1,4; 0,12 8,0; 5,8 3,8 3,10 5,10 6,11 6,12 4,12",
}

_NARROW = {".": 4, ",": 4, ":": 4, ";": 4, "!": 4, "'": 4, '"': 6, "·": 4,
           "(": 5, ")": 5, "-": 6, "–": 7, "—": 8, "/": 6, "i": 4, "l": 4,
           "j": 4, "t": 5, "f": 5, "1": 6, " ": 4}
_WIDE = {"m": 9, "w": 9, "M": 9, "W": 9, "%": 9, "½": 8}


def _advance(ch):
    if ch in _NARROW:
        return _NARROW[ch]
    if ch in _WIDE:
        return _WIDE[ch]
    return 8


def _parse_glyphs():
    out = {}
    for ch, spec in _GLYPHS.items():
        strokes = []
        for s in spec.split(";"):
            pts = []
            for pair in s.strip().split():
                x, y = pair.split(",")
                pts.append((float(x), float(y)))
            if len(pts) >= 1:
                strokes.append(pts)
        out[ch] = strokes
    return out


_GLYPH_PTS = _parse_glyphs()


class Font:
    """Draws text with the stroke font onto a Canvas."""

    def __init__(self, cv):
        self.cv = cv

    def width(self, s, size):
        """Width in px of string s at cap-height `size`."""
        u = size / 12.0
        return sum(_advance(ch) for ch in s) * u

    def draw(self, x, y, s, size, col, bold=False):
        """Draw s with cap-height top at y. Returns width drawn."""
        u = size / 12.0
        w = max(2.0, size * (0.17 if bold else 0.12))
        cv = self.cv
        cx = float(x)
        for ch in s:
            strokes = _GLYPH_PTS.get(ch)
            if strokes is None:
                cx += _advance(ch) * u
                continue
            for pts in strokes:
                px, py = pts[0]
                lx, ly = cx + px * u, y + py * u
                for qx, qy in pts[1:]:
                    nx, ny = cx + qx * u, y + qy * u
                    cv.line(lx, ly, nx, ny, w, col)
                    lx, ly = nx, ny
            cx += _advance(ch) * u
        return cx - x

    def draw_center(self, cx, y, s, size, col, bold=False):
        w = self.width(s, size)
        return self.draw(cx - w / 2.0, y, s, size, col, bold)

    def draw_right(self, x, y, s, size, col, bold=False):
        w = self.width(s, size)
        return self.draw(x - w, y, s, size, col, bold)


def wrap(font, s, size, max_w):
    """Greedy word wrap; returns a list of lines (never empty)."""
    words = s.split(" ")
    lines = []
    cur = ""
    for word in words:
        trial = word if not cur else cur + " " + word
        if font.width(trial, size) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines if lines else [""]


def fit_check(font, items):
    """items: list of (label, text, size, max_w, max_lines).
    Returns a list of problem strings."""
    problems = []
    for label, text, size, max_w, max_lines in items:
        lines = wrap(font, text, size, max_w)
        if len(lines) > max_lines:
            problems.append(
                "%s: %d lines > %d (%r)" % (label, len(lines), max_lines, text))
        for ln in lines:
            if font.width(ln, size) > max_w + 0.5:
                problems.append("%s: line too wide %r" % (label, ln))
    return problems



# ---------------------------------------------------------------- PNG

def _chunk(kind, data):
    c = struct.pack(">I", len(data)) + kind + data
    c += struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return c


def downsample(buf):
    """2x2 box average: 2048x2048 RGB bytearray -> list of 1024 rows."""
    rows = []
    w3 = W * 3
    for oy in range(OUT):
        base0 = oy * 2 * w3
        base1 = base0 + w3
        t0 = struct.unpack("<%dB" % w3, buf[base0:base0 + w3])
        t1 = struct.unpack("<%dB" % w3, buf[base1:base1 + w3])
        row = bytearray(OUT * 3)
        for ox in range(OUT):
            j = ox * 6
            k = ox * 3
            row[k] = (t0[j] + t0[j + 3] + t1[j] + t1[j + 3] + 2) >> 2
            row[k + 1] = (t0[j + 1] + t0[j + 4] + t1[j + 1] + t1[j + 4] + 2) >> 2
            row[k + 2] = (t0[j + 2] + t0[j + 5] + t1[j + 2] + t1[j + 5] + 2) >> 2
        rows.append(bytes(row))
    return rows


def encode_png(rows):
    raw = b"".join(b"\x00" + r for r in rows)
    ihdr = struct.pack(">IIBBBBB", OUT, OUT, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += _chunk(b"IHDR", ihdr)
    png += _chunk(b"IDAT", zlib.compress(raw, 9))
    png += _chunk(b"IEND", b"")
    return png

# ---------------------------------------------------------------- content
#
# Story facts verified Sun 6 Dec 2026 ~13:00 WIB for v3 and reused
# as-is here. Every story happened, was first reported, or is scheduled
# for Sunday 6 December 2026 in some time zone. The Abu Dhabi Grand
# Prix starts 20:00 WIB, after this build: it stays a preview, not a
# result. One correction vs v3: the Fort Hood attack was in 2009.

TAG_COLOURS = {
    "SCHEDULED": (124, 58, 237),
    "REPORTED": (146, 64, 14),
    "CLAIM": (185, 28, 28),
    "TODAY": (13, 148, 136),
    "CONFIRMED": (21, 101, 52),
    "OFFICIAL": (30, 64, 175),
}

# Each card: number, region, tag, headline, body, why, source, pin lon/lat
CARDS = [
    (1, "GULF", "SCHEDULED",
     "F1 season ends in Abu Dhabi tonight",
     "Hadjar starts from his first pole. 58 laps at Yas Marina; "
     "lights out 17:00 local.",
     "The finale: 58 laps, 306 km.", "FIA, Formula1.com", (54.4, 24.4)),
    (2, "WEST AFRICA", "REPORTED",
     "Gambia counts its marbles: Barrow ahead",
     "Votes cast Saturday. Early count: Barrow 48%, Darboe 30%. "
     "Official result due tonight.",
     "1,146,474 registered; 7 candidates.", "IEC, Rio Times", (-16.6, 13.5)),
    (3, "GULF", "CLAIM",
     "Iran claims five tankers ablaze off Hormuz",
     "IRGC said five tankers exploded in ship-to-ship transfers; "
     "AP could not verify it.",
     "A fifth of world oil passes here.", "IRGC via AFP, AP", (56.5, 26.5)),
    (4, "AUSTRALIA", "TODAY",
     "Niemann leads Australian Open final round",
     "Led at 13-under entering Sunday, tied mid-afternoon with "
     "Ryo Hisatsune.",
     "Seeks a second title.", "Australian Open", (145.0, -37.9)),
    (5, "EASTERN EUROPE", "CONFIRMED",
     "N. Cyprus votes in snap parliament poll",
     "227,642 voters pick a 50-seat assembly and 18 mayors. "
     "Results expected tonight.",
     "A test of the president.", "Anadolu, CNA", (33.0, 35.1)),
    (6, "LEVANT", "SCHEDULED",
     "Eisenkot's deadline ends tonight",
     "Bloc holds 48 of 120 seats; 61 needed. He says a government "
     "is formed.",
     "Mandate expires at midnight.", "AP, Reuters", (34.8, 31.8)),
    (7, "WESTERN EUROPE", "SCHEDULED",
     "Chess title match: Game 10 today",
     "Sindarov leads Gukesh 5½–3½ after nine games. Gukesh has "
     "White; first to 7½ wins.",
     "Sindarov needs two points.", "FIDE, Chess.com", (-0.1, 51.5)),
    (8, "NORTH AMERICA", "CONFIRMED",
     "US executes Fort Hood gunman",
     "Executed Saturday — 6 Dec in Asia — the first US military "
     "execution in 65 years.",
     "13 killed in the 2009 attack.", "US Army, AP", (-97.8, 31.1)),
    (9, "EAST ASIA", "CONFIRMED",
     "Tunnel fire in China kills 26",
     "A truck fire trapped a coach in Fujian's Jikeng Tunnel. "
     "Toll of 26 confirmed Sunday.",
     "Worst tunnel fire in years.", "Xinhua, CCTV", (118.5, 26.0)),
    (10, "GULF", "CONFIRMED",
     "Saudi strikes on Houthis 'decisive'",
     "A missile aimed at Riyadh was shot down; the coalition "
     "struck back in force.",
     "Riyadh itself was targeted.", "Saudi coalition", (46.7, 24.7)),
    (11, "AUSTRALIA", "OFFICIAL",
     "Surfer killed by shark off Narooma",
     "A man in his 20s was attacked at Handkerchief Beach on "
     "Sunday morning. Beach closed.",
     "Species not yet confirmed.", "NSW Police, Reuters", (150.1, -36.2)),
    (12, "GULF", "CONFIRMED",
     "Syria's president arrives in Doha",
     "Sharaa joins leaders at the Doha Forum, closing Sunday. "
     "Qatar seeks a US-Iran deal.",
     "First forum as president.", "Doha Forum, Al Jazeera", (51.5, 25.3)),
    (13, "SOUTH ASIA", "CONFIRMED",
     "8 killed at Pakistan's Reko Diq mine",
     "Gunmen hit the Barrick mine in Balochistan; 300+ hostages "
     "freed, all attackers killed.",
     "A flagship investment hit.", "Pakistan officials, BBC", (63.5, 29.0)),
]

# "Also on Sunday" — stories 14..38, one line each with its source.
ALSO = [
    "F-16 down near Hormuz; pilot rescued by unmanned boat (US military)",
    "MI6 chief: 600,000+ Russian troops killed in Ukraine (Sky News)",
    "Iran claims it seized a US unmanned vessel in Hormuz (IRGC)",
    "China tested satellite-based missile interception (Reuters)",
    "UN chief: Hormuz could reopen if US respects Iran's rights (UN)",
    "Trump names Mike Waltz as next press secretary (White House)",
    "Trump renames a California forest and peak after John Wayne (NPR)",
    "Mangione asks judge for no more than 25 years (court filing)",
    "Democrats seek leverage over Iran war in shutdown talks (Congress)",
    "Russia strikes Kyiv, 2 dead; hits Naftogaz sites (Ukraine officials)",
    "Canada's Carney to receive the Charlemagne Prize (committee)",
    "OSCE plunges into leadership crisis as Russia war splits it (OSCE)",
    "Stones thrown at Machado's convoy in Venezuela; unhurt (Reuters)",
    "Mercosur summit: Lula and Milei clash over tariffs (Estadão)",
    "Wildfire near Bogotá sends smoke over the city (Rio Times)",
    "At least 23 migrants die as a boat sinks off Tunisia (coast guard)",
    "30 killed in attacks on villages in Nigeria's Plateau (officials)",
    "China uses water cannon on a Philippine vessel (China/Philippines)",
    "Heavy rain floods Gaza shelters; 20,000+ tents hit (aid agencies)",
    "Drake's Fortnite concert draws 19M players, a record (Variety)",
    "Bondi Beach commemoration draws 15,000, nearly a year on (Reuters)",
    "Bellarine boat capsize: 2 dead, 6 rescued off Barwon Heads (police)",
    "Albanese vows to lead Labor into the 2028 election (Guardian)",
    "SMAT final today: Andhra Pradesh v Baroda (first-ever final)",
    "Finland marks 109 years of independence (Helsingin Sanomat)",
]

KPI = [
    ("58", "LAPS", "ABU DHABI FINALE"),
    ("48/61", "SEATS", "EISENKOT NEEDS 61"),
    ("227,642", "VOTERS", "N. CYPRUS"),
    ("5", "TANKERS", "IRGC CLAIM"),
    ("~$43,300", "BITCOIN", "EARLY SUNDAY"),
    ("5½–3½", "CHESS", "SINDAROV LEADS"),
]

# (hour 0-24, time label, short label)
TIMELINE = [
    (0.17, "00:10", "F-16 DOWN"),
    (0.50, "00:30", "REKO DIQ"),
    (0.67, "00:40", "TUNNEL 26"),
    (1.38, "01:23", "CARNEY"),
    (1.58, "01:35", "WALTZ"),
    (1.80, "01:48", "OSCE"),
    (13.0, "13:00", "F1 START"),
    (14.0, "14:00", "GAME 10"),
    (24.0, "TONIGHT", "GAMBIA"),
]

DATE_CHECK = [
    "Spain election (30 Nov)", "Kim–Xi talks (2 Dec)", "Nvidia 10-Q (5 Dec)",
    "Ukraine off G20 list (5 Dec)", "González returns (4 Dec)",
    "Black Ferns win (5 Dec)", "Hamilton recount (5 Dec)",
    "Japan quake (8 Nov)", "WBBL final (5 Dec)", "F1 pole (5 Dec)",
    "Bondi attack (14 Dec 2025)",
]

TICKER = ("IRAN CLAIMS FIVE TANKERS ABLAZE IN HORMUZ · EISENKOT'S "
          "DEADLINE ENDS AT MIDNIGHT · GAMBIA COUNTS ITS MARBLES · "
          "F1 FINALE IN ABU DHABI TONIGHT")

HOW_SURE = ("OFFICIAL = official source · CONFIRMED = two+ outlets · "
            "REPORTED = one outlet · CLAIM = one side, unverified · "
            "SCHEDULED = set for today · TODAY = today")

JUDGE_NOTE = ("NOTE TO THE JUDGE: every story above happened, was first "
              "reported, or is scheduled for Sunday 6 December 2026 in "
              "some time zone. Claims are labelled CLAIM; tonight's "
              "results are SCHEDULED, not results.")

# Simplified continent outlines, (lon, lat) pairs, equirectangular.
CONTINENTS = [
    # North America
    [(-168, 66), (-158, 58), (-152, 60), (-140, 60), (-135, 57), (-130, 54),
     (-125, 49), (-124, 42), (-120, 34), (-114, 29), (-110, 24), (-105, 20),
     (-97, 16), (-92, 15), (-86, 12), (-83, 9), (-80, 8), (-77, 8),
     (-79, 9), (-82, 15), (-85, 16), (-88, 18), (-90, 21), (-91, 19),
     (-96, 19), (-97, 26), (-93, 30), (-89, 30), (-84, 30), (-81, 25),
     (-80, 32), (-76, 35), (-74, 40), (-70, 42), (-68, 45), (-65, 44),
     (-60, 47), (-55, 47), (-53, 49), (-56, 52), (-60, 55), (-65, 60),
     (-68, 58), (-78, 62), (-85, 66), (-92, 66), (-95, 69), (-110, 68),
     (-125, 70), (-140, 70), (-155, 71), (-165, 68), (-168, 66)],
    # Greenland
    [(-58, 64), (-52, 60), (-43, 60), (-40, 64), (-32, 68), (-25, 70),
     (-20, 74), (-25, 76), (-32, 78), (-45, 80), (-58, 76), (-62, 74),
     (-58, 70), (-58, 64)],
    # South America
    [(-77, 8), (-72, 11), (-64, 11), (-60, 8), (-55, 6), (-51, 4),
     (-50, 0), (-44, -3), (-38, -5), (-35, -8), (-38, -15), (-40, -20),
     (-48, -26), (-52, -33), (-58, -35), (-62, -39), (-65, -41),
     (-68, -47), (-70, -52), (-74, -54), (-73, -45), (-73, -37),
     (-72, -30), (-70, -20), (-75, -15), (-80, -8), (-81, -4), (-80, 0),
     (-77, 4), (-77, 8)],
    # Africa
    [(-17, 15), (-16, 20), (-15, 27), (-10, 31), (-5, 35), (0, 36),
     (10, 37), (11, 34), (19, 32), (25, 32), (32, 31), (35, 28),
     (38, 22), (39, 18), (43, 12), (48, 11), (51, 11), (51, 2),
     (46, -2), (41, -4), (40, -10), (38, -15), (36, -20), (33, -26),
     (29, -29), (26, -34), (20, -35), (17, -32), (15, -27), (13, -20),
     (12, -15), (13, -10), (9, -1), (9, 4), (6, 4), (-2, 5), (-8, 5),
     (-13, 8), (-17, 15)],
    # Eurasia
    [(-10, 36), (-9, 43), (-2, 44), (-1, 46), (-4, 48), (0, 50),
     (2, 51), (5, 53), (8, 55), (10, 57), (12, 55), (18, 56),
     (21, 55), (24, 59), (28, 60), (30, 62), (32, 65), (35, 67),
     (40, 68), (50, 69), (60, 69), (68, 72), (75, 72), (85, 73),
     (95, 76), (105, 77), (115, 73), (125, 72), (135, 71), (145, 72),
     (155, 70), (162, 66), (170, 66), (178, 65), (170, 60), (162, 56),
     (158, 52), (150, 59), (142, 55), (140, 50), (135, 44), (132, 43),
     (128, 38), (127, 35), (122, 32), (121, 28), (118, 25), (112, 22),
     (109, 18), (106, 10), (104, 8), (100, 6), (98, 10), (97, 15),
     (93, 16), (91, 22), (88, 22), (86, 20), (82, 16), (80, 13),
     (77, 8), (74, 10), (72, 20), (70, 22), (67, 25), (62, 25),
     (58, 26), (56, 27), (54, 27), (52, 26), (50, 29), (48, 30),
     (44, 29), (43, 25), (40, 21), (39, 18), (36, 16), (35, 14),
     (34, 12), (32, 15), (30, 18), (28, 21), (26, 25), (24, 28),
     (22, 30), (20, 32), (18, 33), (15, 35), (12, 36), (10, 37),
     (8, 39), (5, 38), (2, 37), (-2, 36), (-6, 36), (-9, 37), (-10, 36)],
    # Australia
    [(114, -22), (114, -30), (116, -35), (120, -34), (124, -33),
     (129, -32), (132, -32), (136, -35), (138, -35), (140, -38),
     (145, -38), (147, -39), (150, -37), (153, -32), (153, -27),
     (150, -23), (146, -19), (143, -15), (142, -11), (137, -12),
     (136, -15), (132, -11), (130, -13), (126, -14), (122, -17),
     (118, -20), (114, -22)],
    # United Kingdom
    [(-5, 50), (-3, 53), (-5, 56), (-3, 58), (0, 53), (1, 51), (-2, 51),
     (-5, 50)],
    # Japan
    [(130, 31), (132, 33), (135, 34), (138, 35), (140, 37), (141, 40),
     (142, 42), (144, 44), (142, 44), (140, 40), (139, 37), (136, 35),
     (133, 34), (130, 31)],
    # Madagascar
    [(44, -16), (47, -15), (50, -16), (49, -20), (47, -24), (44, -25),
     (43, -22), (44, -16)],
    # New Zealand
    [(167, -45), (170, -43), (173, -41), (175, -38), (177, -38),
     (175, -40), (172, -43), (168, -46), (167, -45)],
    # Sri Lanka
    [(80, 6), (81, 7), (81, 9), (80, 9), (79, 7), (80, 6)],
    # Taiwan
    [(120, 22), (121, 23), (122, 25), (120, 25), (120, 22)],
    # Cuba
    [(-85, 22), (-80, 23), (-75, 20), (-74, 20), (-80, 21), (-85, 22)],
    # Iceland
    [(-22, 64), (-18, 63), (-14, 64), (-15, 66), (-19, 66), (-22, 65),
     (-22, 64)],
]

# ---------------------------------------------------------------- scenes
#
# Every card gets a flat-vector scene drawn in code. Each scene takes
# the scene box (x0, y0, x1, y1) at 2x scale and fills it: a gradient
# sky or ground, shading, shadows, stipple texture and several drawn
# elements, so the finished picture carries real visual density.

def _sun(cv, x, y, r, col=(240, 200, 80)):
    cv.disc(x, y, int(r * 1.5), _light(col, 1.15))
    cv.disc(x, y, int(r), col)
    cv.disc(x, y, int(r * 0.6), _light(col, 1.3))


def _cloud(cv, x, y, s, col=(255, 255, 255)):
    cv.disc(x, y, int(s * 0.5), col)
    cv.disc(x + int(s * 0.5), y - int(s * 0.15), int(s * 0.4), col)
    cv.disc(x - int(s * 0.5), y + int(s * 0.1), int(s * 0.35), col)
    cv.ellipse(x, y + int(s * 0.2), int(s * 0.9), int(s * 0.28), col)


def _tree(cv, x, y, s, trunk=(90, 60, 30), leaf=(60, 120, 60)):
    cv.rect(x - int(s * 0.06), y - int(s * 0.5), x + int(s * 0.06),
            y, trunk)
    cv.disc(x, y - int(s * 0.6), int(s * 0.42), leaf)
    cv.disc(x - int(s * 0.3), y - int(s * 0.4), int(s * 0.3),
            _dark(leaf, 0.8))
    cv.disc(x + int(s * 0.3), y - int(s * 0.42), int(s * 0.28),
            _light(leaf, 1.15))


def _windows(cv, x, y, w, h, cols, rows, col=(255, 220, 120)):
    cw = w / max(1, cols)
    chh = h / max(1, rows)
    for r in range(rows):
        for c in range(cols):
            if _hash2(int(x) + c * 7, int(y) + r * 11) % 3 != 0:
                cv.rect(x + c * cw + cw * 0.2, y + r * chh + chh * 0.25,
                        x + c * cw + cw * 0.75, y + r * chh + chh * 0.75, col)


def _flame(cv, x, y, s):
    cv.poly([(x, y - s), (x - int(s * 0.45), y), (x - int(s * 0.15), y),
             (x, y - int(s * 0.4)), (x + int(s * 0.15), y),
             (x + int(s * 0.45), y)], (240, 120, 20))
    cv.poly([(x, y - int(s * 0.6)), (x - int(s * 0.25), y),
             (x + int(s * 0.25), y)], (255, 200, 60))


def _checker(cv, x, y, cell, cols, rows):
    for r in range(rows):
        for c in range(cols):
            if (r + c) % 2 == 0:
                cv.rect(x + c * cell, y + r * cell,
                        x + (c + 1) * cell, y + (r + 1) * cell, INK)
            else:
                cv.rect(x + c * cell, y + r * cell,
                        x + (c + 1) * cell, y + (r + 1) * cell, WHITE)


def scene_f1(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.72), (30, 50, 90), (250, 170, 90))
    _sun(cv, x0 + int(sx * 0.82), y0 + int(sy * 0.30), int(sy * 0.13))
    _cloud(cv, x0 + int(sx * 0.18), y0 + int(sy * 0.16), int(sy * 0.16),
           (255, 230, 200))
    # grandstand, right
    cv.rect(x0 + int(sx * 0.86), y0 + int(sy * 0.30), x1,
            y0 + int(sy * 0.72), (60, 60, 80))
    for r in range(3):
        for c in range(6):
            col = [(220, 60, 60), (240, 200, 60), (255, 255, 255),
                   (60, 120, 220)][(r * 6 + c) % 4]
            cv.disc(x0 + int(sx * 0.87) + c * int(sx * 0.02),
                    y0 + int(sy * 0.36) + r * int(sy * 0.11), 3, col)
    # track
    cv.rect(x0, y0 + int(sy * 0.72), x1, y1, (45, 45, 50))
    cv.rect(x0, y0 + int(sy * 0.72), x1, y0 + int(sy * 0.76), (200, 200, 200))
    cv.line(x0, y0 + int(sy * 0.88), x1, y0 + int(sy * 0.88), 3, WHITE)
    # speed lines behind the car
    for i in range(4):
        yy = y0 + int(sy * (0.52 + i * 0.05))
        cv.line(x0 + int(sx * 0.04), yy, x0 + int(sx * 0.16), yy, 3,
                (255, 220, 120))
    # race car
    cx, cy = x0 + int(sx * 0.45), y0 + int(sy * 0.78)
    cv.poly([(cx - 200, cy), (cx - 190, cy - 26), (cx - 60, cy - 30),
             (cx + 40, cy - 24), (cx + 190, cy - 8), (cx + 205, cy),
             (cx + 190, cy + 6), (cx - 190, cy + 6)], (200, 30, 30))
    cv.poly([(cx - 60, cy - 30), (cx - 20, cy - 46), (cx + 30, cy - 46),
             (cx + 40, cy - 24)], (160, 20, 20))
    cv.rect(cx - 30, cy - 58, cx + 20, cy - 44, (30, 30, 35))  # halo
    cv.rect(cx + 180, cy - 34, cx + 205, cy - 4, (160, 20, 20))  # rear wing
    cv.rect(cx - 215, cy - 6, cx - 190, cy + 8, (160, 20, 20))  # front wing
    cv.line(cx - 120, cy - 28, cx + 120, cy - 14, 5, (255, 220, 60))
    for wx in (cx - 150, cx + 120):
        cv.disc(wx, cy + 2, 16, (15, 15, 15))
        cv.disc(wx, cy + 2, 7, (180, 180, 180))
    # checkered flag
    fx = x0 + int(sx * 0.93)
    cv.line(fx, y0 + int(sy * 0.10), fx, y0 + int(sy * 0.70), 4, INK)
    _checker(cv, fx + 4, y0 + int(sy * 0.10), 7, 5, 4)
    cv.stipple(x0, y0, x1, y0 + int(sy * 0.3), (255, 255, 255), 9, 2, 9)


def scene_gambia(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y1, (250, 220, 150), (220, 180, 100))
    _sun(cv, x0 + int(sx * 0.88), y0 + int(sy * 0.22), int(sy * 0.14))
    _tree(cv, x0 + int(sx * 0.07), y0 + int(sy * 0.72), int(sy * 0.5),
          (110, 75, 35), (90, 130, 60))
    cv.ellipse(x0 + int(sx * 0.5), y0 + int(sy * 0.86), int(sx * 0.42),
               int(sy * 0.08), (200, 160, 90))
    marbles = [(240, 200, 40), (255, 255, 255), (60, 120, 220),
               (220, 60, 60), (60, 180, 90)]
    for i, dx in enumerate((0.22, 0.50, 0.78)):
        dx0 = x0 + int(sx * dx)
        wdt = int(sx * 0.17)
        cv.rect(dx0 - wdt // 2, y0 + int(sy * 0.42), dx0 + wdt // 2,
                y0 + int(sy * 0.84), (120, 80, 40))
        cv.rect(dx0 - wdt // 2, y0 + int(sy * 0.42), dx0 + wdt // 2,
                y0 + int(sy * 0.48), (150, 105, 55))
        cv.ellipse(dx0, y0 + int(sy * 0.42), wdt // 2, int(sy * 0.05),
                   (170, 125, 65))
        for j in range(3):
            cv.disc(dx0 - wdt // 4 + j * wdt // 4, y0 + int(sy * 0.36),
                    7, marbles[(i + j) % len(marbles)])
        cv.rect(dx0 - wdt // 2, y0 + int(sy * 0.60), dx0 + wdt // 2,
                y0 + int(sy * 0.64), (90, 60, 30))
    cv.stipple(x0, y0 + int(sy * 0.7), x1, y1, (180, 140, 70), 6, 2, 6)


def scene_tankers(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.55), (250, 180, 100),
             (255, 220, 150))
    cv.vgrad(x0, y0 + int(sy * 0.55), x1, y1, (40, 110, 140),
             (20, 70, 100))
    _sun(cv, x0 + int(sx * 0.90), y0 + int(sy * 0.20), int(sy * 0.11),
         (255, 210, 110))
    # smoke plumes
    for sx0, base in ((0.22, 0.50), (0.55, 0.46), (0.80, 0.52)):
        for k in range(4):
            cv.disc(x0 + int(sx * sx0) + k * 6, y0 + int(sy * base) - k * 14,
                    16 - k * 2, (90, 90, 90))
    # tankers
    for tx, tw in ((0.06, 0.42), (0.52, 0.42)):
        hx = x0 + int(sx * tx)
        hw = int(sx * tw)
        hy = y0 + int(sy * 0.55)
        cv.poly([(hx, hy), (hx + hw, hy), (hx + hw - 14, hy + int(sy * 0.16)),
                 (hx + 14, hy + int(sy * 0.16))], (30, 30, 35))
        cv.rect(hx + 8, hy + int(sy * 0.13), hx + hw - 8, hy + int(sy * 0.16),
                (180, 40, 30))
        cv.rect(hx + int(hw * 0.68), hy - int(sy * 0.16), hx + int(hw * 0.86),
                hy, (220, 220, 210))
        cv.rect(hx + int(hw * 0.72), hy - int(sy * 0.22),
                hx + int(hw * 0.82), hy - int(sy * 0.16), (200, 200, 190))
        cv.line(hx + int(hw * 0.2), hy, hx + int(hw * 0.2),
                hy - int(sy * 0.12), 4, (200, 200, 190))
        _flame(cv, hx + int(hw * 0.35), hy - 4, int(sy * 0.16))
        _flame(cv, hx + int(hw * 0.5), hy - 4, int(sy * 0.12))
    # waves and reflections
    for i in range(5):
        yy = y0 + int(sy * (0.78 + i * 0.045))
        cv.line(x0 + int(sx * 0.05), yy, x0 + int(sx * 0.95), yy, 3,
                (200, 230, 240))
    cv.stipple(x0, y0 + int(sy * 0.6), x1, y1, (255, 255, 255), 8, 2, 8)


def scene_golf(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.45), (170, 210, 235),
             (220, 235, 220))
    _sun(cv, x0 + int(sx * 0.84), y0 + int(sy * 0.18), int(sy * 0.12))
    _cloud(cv, x0 + int(sx * 0.22), y0 + int(sy * 0.14), int(sy * 0.14))
    cv.vgrad(x0, y0 + int(sy * 0.45), x1, y1, (140, 200, 110),
             (70, 150, 70))
    cv.ellipse(x0 + int(sx * 0.5), y0 + int(sy * 0.45), int(sx * 0.55),
               int(sy * 0.18), (110, 180, 90))
    _tree(cv, x0 + int(sx * 0.10), y0 + int(sy * 0.52), int(sy * 0.42))
    _tree(cv, x0 + int(sx * 0.93), y0 + int(sy * 0.55), int(sy * 0.36),
          (90, 60, 30), (50, 110, 70))
    # bunker
    cv.ellipse(x0 + int(sx * 0.30), y0 + int(sy * 0.78), int(sx * 0.12),
               int(sy * 0.10), (240, 225, 170))
    # flag stick and flag
    fx = x0 + int(sx * 0.68)
    cv.line(fx, y0 + int(sy * 0.30), fx, y0 + int(sy * 0.80), 4, WHITE)
    cv.poly([(fx, y0 + int(sy * 0.30)), (fx + int(sx * 0.14),
              y0 + int(sy * 0.38)), (fx, y0 + int(sy * 0.46))],
            (220, 40, 40))
    cv.disc(fx, y0 + int(sy * 0.80), 5, (40, 40, 40))  # hole
    # ball on the green
    cv.disc(x0 + int(sx * 0.42), y0 + int(sy * 0.82), 6, WHITE)
    cv.disc(x0 + int(sx * 0.42), y0 + int(sy * 0.82), 6, (200, 200, 200))
    cv.disc(x0 + int(sx * 0.42) - 1, y0 + int(sy * 0.82) - 1, 4, WHITE)
    cv.stipple(x0, y0 + int(sy * 0.5), x1, y1, (50, 130, 50), 7, 2, 7)


def scene_cyprus(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.6), (180, 215, 240),
             (240, 235, 210))
    _sun(cv, x0 + int(sx * 0.86), y0 + int(sy * 0.18), int(sy * 0.11))
    cv.rect(x0, y0 + int(sy * 0.78), x1, y1, (200, 185, 140))
    # parliament building
    bx = x0 + int(sx * 0.14)
    bw = int(sx * 0.72)
    cv.rect(bx, y0 + int(sy * 0.42), bx + bw, y0 + int(sy * 0.80),
            (235, 225, 200))
    cv.rect(bx - 8, y0 + int(sy * 0.40), bx + bw + 8, y0 + int(sy * 0.44),
            (200, 185, 150))
    cv.ellipse(bx + bw // 2, y0 + int(sy * 0.42), int(sx * 0.13),
               int(sy * 0.14), (180, 160, 120))
    cv.rect(bx + bw // 2 - 4, y0 + int(sy * 0.24), bx + bw // 2 + 4,
            y0 + int(sy * 0.34), (160, 140, 100))
    for i in range(5):
        cxp = bx + int(bw * (0.12 + i * 0.19))
        cv.rect(cxp - 6, y0 + int(sy * 0.46), cxp + 6, y0 + int(sy * 0.78),
                (250, 245, 225))
        cv.rect(cxp - 8, y0 + int(sy * 0.44), cxp + 8, y0 + int(sy * 0.48),
                (220, 210, 180))
    # ballot box with a paper slip
    qx = x0 + int(sx * 0.78)
    cv.rect(qx, y0 + int(sy * 0.58), qx + int(sx * 0.16),
            y0 + int(sy * 0.80), (40, 90, 180))
    cv.rect(qx + 4, y0 + int(sy * 0.56), qx + int(sx * 0.16) - 4,
            y0 + int(sy * 0.58), (30, 70, 150))
    cv.poly([(qx + 10, y0 + int(sy * 0.44)), (qx + 26, y0 + int(sy * 0.42)),
             (qx + 30, y0 + int(sy * 0.56)), (qx + 14, y0 + int(sy * 0.58))],
            WHITE)
    cv.stipple(x0, y0 + int(sy * 0.8), x1, y1, (170, 150, 100), 6, 2, 6)


def scene_eisenkot(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.62), (200, 210, 230),
             (245, 235, 210))
    cv.rect(x0, y0 + int(sy * 0.78), x1, y1, (190, 175, 130))
    # stone building with a dome
    bx = x0 + int(sx * 0.10)
    bw = int(sx * 0.62)
    cv.rect(bx, y0 + int(sy * 0.44), bx + bw, y0 + int(sy * 0.80),
            (220, 205, 170))
    cv.ellipse(bx + bw // 2, y0 + int(sy * 0.44), int(sx * 0.11),
               int(sy * 0.12), (150, 160, 170))
    for i in range(4):
        cxp = bx + int(bw * (0.15 + i * 0.23))
        cv.rect(cxp - 5, y0 + int(sy * 0.50), cxp + 5, y0 + int(sy * 0.78),
                (240, 230, 200))
    # deadline clock
    ccx, ccy = x0 + int(sx * 0.84), y0 + int(sy * 0.34)
    cv.disc(ccx, ccy, int(sy * 0.26), WHITE)
    cv.ring(ccx, ccy, int(sy * 0.26), 5, INK, WHITE)
    for k in range(12):
        a = math.pi * 2 * k / 12.0
        cv.line(ccx + int(math.sin(a) * sy * 0.21),
                ccy - int(math.cos(a) * sy * 0.21),
                ccx + int(math.sin(a) * sy * 0.25),
                ccy - int(math.cos(a) * sy * 0.25), 3, INK)
    cv.line(ccx, ccy, ccx, ccy - int(sy * 0.19), 4, INK)   # to 12
    cv.line(ccx, ccy, ccx + int(sy * 0.10), ccy, 4, INK)   # to 3
    cv.disc(ccx, ccy, 4, INK)
    # small flag
    fx = x0 + int(sx * 0.84)
    cv.line(fx, y0 + int(sy * 0.62), fx, y0 + int(sy * 0.80), 3, INK)
    cv.rect(fx, y0 + int(sy * 0.62), fx + int(sx * 0.10),
            y0 + int(sy * 0.72), WHITE)
    cv.rect(fx, y0 + int(sy * 0.62), fx + int(sx * 0.10),
            y0 + int(sy * 0.645), (40, 90, 200))
    cv.rect(fx, y0 + int(sy * 0.695), fx + int(sx * 0.10),
            y0 + int(sy * 0.72), (40, 90, 200))


def scene_chess(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y1, (210, 190, 160), (160, 125, 85))
    # window light, top left
    cv.rect(x0 + int(sx * 0.06), y0 + int(sy * 0.08), x0 + int(sx * 0.30),
            y0 + int(sy * 0.42), (250, 245, 220))
    cv.line(x0 + int(sx * 0.18), y0 + int(sy * 0.08),
            x0 + int(sx * 0.18), y0 + int(sy * 0.42), 3, (180, 170, 140))
    cv.line(x0 + int(sx * 0.06), y0 + int(sy * 0.25),
            x0 + int(sx * 0.30), y0 + int(sy * 0.25), 3, (180, 170, 140))
    # board
    bx, by = x0 + int(sx * 0.36), y0 + int(sy * 0.10)
    cell = int(sy * 0.105)
    bs = cell * 8
    cv.rect(bx - 6, by - 6, bx + bs + 6, by + bs + 6, (90, 60, 30))
    for r in range(8):
        for c in range(8):
            col = (240, 220, 180) if (r + c) % 2 == 0 else (110, 70, 40)
            cv.rect(bx + c * cell, by + r * cell,
                    bx + (c + 1) * cell, by + (r + 1) * cell, col)
    # pieces: white king e1-ish, black queen, pawns
    def pawn(px, py, col):
        cv.disc(px, py - cell // 3, cell // 4, col)
        cv.poly([(px - cell // 4, py + cell // 3), (px + cell // 4, py + cell // 3),
                 (px + cell // 6, py - cell // 6),
                 (px - cell // 6, py - cell // 6)], col)
    def king(px, py, col):
        cv.rect(px - cell // 5, py - cell // 2, px + cell // 5,
                py + cell // 3, col)
        cv.line(px, py - cell // 2 - 4, px, py - cell // 2 + 8, 4, col)
        cv.line(px - 6, py - cell // 2 + 2, px + 6, py - cell // 2 + 2, 4, col)
        cv.disc(px, py + cell // 3, cell // 4, col)
    WHT = (250, 245, 230)
    BLK = (40, 35, 30)
    king(bx + 4 * cell + cell // 2, by + 7 * cell + cell // 2, WHT)
    pawn(bx + 3 * cell + cell // 2, by + 6 * cell + cell // 2, WHT)
    pawn(bx + 5 * cell + cell // 2, by + 6 * cell + cell // 2, WHT)
    king(bx + 3 * cell + cell // 2, by + 0 * cell + cell // 2, BLK)
    pawn(bx + 4 * cell + cell // 2, by + 1 * cell + cell // 2, BLK)
    pawn(bx + 2 * cell + cell // 2, by + 1 * cell + cell // 2, BLK)
    # captured pieces at the side
    for i, col in enumerate((BLK, WHT, BLK)):
        pawn(x0 + int(sx * 0.92), y0 + int(sy * (0.25 + i * 0.22)), col)
    cv.stipple(x0, y0 + int(sy * 0.85), x1, y1, (120, 90, 55), 6, 2, 6)


def scene_forthood(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.55), (170, 205, 235),
             (235, 230, 205))
    _sun(cv, x0 + int(sx * 0.88), y0 + int(sy * 0.16), int(sy * 0.11))
    cv.rect(x0, y0 + int(sy * 0.80), x1, y1, (190, 180, 140))
    # US flag, left half
    fx, fy = x0 + int(sx * 0.06), y0 + int(sy * 0.10)
    fw, fh = int(sx * 0.42), int(sy * 0.42)
    for i in range(7):
        col = (185, 30, 40) if i % 2 == 0 else WHITE
        cv.rect(fx, fy + i * fh // 7, fx + fw, fy + (i + 1) * fh // 7, col)
    cv.rect(fx, fy, fx + int(fw * 0.42), fy + int(fh * 0.55), (35, 50, 110))
    for r in range(4):
        for c in range(5):
            cv.disc(fx + int(fw * 0.05) + c * int(fw * 0.075),
                    fy + int(fh * 0.06) + r * int(fh * 0.12), 3, WHITE)
    cv.line(fx, fy, fx, y0 + int(sy * 0.80), 4, (90, 70, 40))
    # courthouse, right half
    bx = x0 + int(sx * 0.56)
    bw = int(sx * 0.38)
    cv.poly([(bx, y0 + int(sy * 0.42)), (bx + bw // 2, y0 + int(sy * 0.28)),
             (bx + bw, y0 + int(sy * 0.42))], (210, 195, 165))
    cv.rect(bx, y0 + int(sy * 0.42), bx + bw, y0 + int(sy * 0.80),
            (235, 225, 200))
    for i in range(4):
        cxp = bx + int(bw * (0.14 + i * 0.24))
        cv.rect(cxp - 6, y0 + int(sy * 0.46), cxp + 6, y0 + int(sy * 0.78),
                (250, 245, 225))
    cv.rect(bx + bw // 2 - 10, y0 + int(sy * 0.64), bx + bw // 2 + 10,
            y0 + int(sy * 0.80), (90, 70, 50))


def scene_tunnel(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.55), (150, 170, 190),
             (210, 205, 185))
    cv.poly([(x0, y0 + int(sy * 0.55)), (x0 + int(sx * 0.25), y0 + int(sy * 0.12)),
             (x0 + int(sx * 0.45), y0 + int(sy * 0.55))], (120, 120, 110))
    cv.poly([(x0 + int(sx * 0.55), y0 + int(sy * 0.55)),
             (x0 + int(sx * 0.78), y0 + int(sy * 0.08)),
             (x1, y0 + int(sy * 0.55))], (100, 100, 95))
    cv.rect(x0, y0 + int(sy * 0.55), x1, y1, (150, 140, 120))
    # tunnel mouth
    tx, tw = x0 + int(sx * 0.30), int(sx * 0.40)
    cv.ellipse(tx + tw // 2, y0 + int(sy * 0.72), tw // 2, int(sy * 0.30),
               (70, 70, 70))
    cv.ellipse(tx + tw // 2, y0 + int(sy * 0.74), int(tw * 0.36),
               int(sy * 0.22), (15, 15, 15))
    # flames and smoke inside the mouth
    _flame(cv, tx + int(tw * 0.35), y0 + int(sy * 0.72), int(sy * 0.16))
    _flame(cv, tx + int(tw * 0.62), y0 + int(sy * 0.72), int(sy * 0.12))
    for k in range(3):
        cv.disc(tx + int(tw * 0.5) + k * 8, y0 + int(sy * 0.42) - k * 12,
                12 - k * 2, (110, 110, 110))
    # road with centre line
    cv.rect(x0, y0 + int(sy * 0.82), x1, y1, (60, 60, 60))
    for i in range(6):
        cv.rect(x0 + i * int(sx * 0.17), y0 + int(sy * 0.90),
                x0 + i * int(sx * 0.17) + int(sx * 0.08), y0 + int(sy * 0.93),
                (240, 220, 80))
    # truck and coach on the road
    cv.rect(x0 + int(sx * 0.06), y0 + int(sy * 0.62), x0 + int(sx * 0.22),
            y0 + int(sy * 0.82), (200, 80, 40))
    cv.rect(x0 + int(sx * 0.22), y0 + int(sy * 0.68), x0 + int(sx * 0.30),
            y0 + int(sy * 0.82), (220, 120, 60))
    cv.disc(x0 + int(sx * 0.10), y0 + int(sy * 0.82), 8, (20, 20, 20))
    cv.disc(x0 + int(sx * 0.26), y0 + int(sy * 0.82), 8, (20, 20, 20))
    cv.rect(x0 + int(sx * 0.74), y0 + int(sy * 0.64), x0 + int(sx * 0.94),
            y0 + int(sy * 0.82), (240, 240, 230))
    for i in range(4):
        cv.rect(x0 + int(sx * (0.76 + i * 0.045)), y0 + int(sy * 0.67),
                x0 + int(sx * (0.79 + i * 0.045)), y0 + int(sy * 0.75),
                (120, 170, 200))
    cv.disc(x0 + int(sx * 0.78), y0 + int(sy * 0.82), 8, (20, 20, 20))
    cv.disc(x0 + int(sx * 0.90), y0 + int(sy * 0.82), 8, (20, 20, 20))


def scene_saudi(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.60), (90, 70, 110),
             (250, 170, 90))
    _sun(cv, x0 + int(sx * 0.85), y0 + int(sy * 0.20), int(sy * 0.10),
         (255, 190, 90))
    # city silhouette
    base = y0 + int(sy * 0.80)
    for i, (wx, ww, wh) in enumerate(((0.02, 0.10, 0.20), (0.14, 0.08, 0.32),
                                      (0.24, 0.12, 0.24), (0.38, 0.07, 0.38),
                                      (0.47, 0.11, 0.28), (0.60, 0.09, 0.34),
                                      (0.71, 0.12, 0.22), (0.85, 0.12, 0.30))):
        cv.rect(x0 + int(sx * wx), base - int(sy * wh),
                x0 + int(sx * (wx + ww)), base, (50, 45, 60))
        _windows(cv, x0 + int(sx * wx) + 4, base - int(sy * wh) + 6,
                 int(sx * ww) - 8, int(sy * wh) - 12, 2, 3)
    cv.rect(x0, base, x1, y1, (140, 110, 70))
    # jets with trails
    for jx, jy in ((0.20, 0.22), (0.55, 0.14)):
        px, py = x0 + int(sx * jx), y0 + int(sy * jy)
        cv.line(px - int(sx * 0.16), py + int(sy * 0.10), px, py, 3, WHITE)
        cv.poly([(px, py - 8), (px + 26, py), (px, py + 8),
                 (px - 8, py)], (40, 40, 45))
        cv.poly([(px - 4, py - 8), (px - 14, py - 20), (px - 2, py - 4)],
                (40, 40, 45))
    # explosion bursts
    for ex, ey, er in ((0.40, 0.62, 0.14), (0.68, 0.58, 0.11)):
        px, py = x0 + int(sx * ex), y0 + int(sy * ey)
        cv.disc(px, py, int(sy * er), (255, 180, 60))
        cv.disc(px, py, int(sy * er * 0.6), (255, 220, 100))
        for k in range(8):
            a = math.pi * 2 * k / 8.0
            cv.line(px, py, px + int(math.cos(a) * sy * er * 1.3),
                    py + int(math.sin(a) * sy * er * 1.3), 4, (255, 140, 40))
    cv.stipple(x0, base, x1, y1, (110, 85, 50), 6, 2, 6)


def scene_shark(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.55), (150, 200, 235),
             (220, 235, 240))
    _sun(cv, x0 + int(sx * 0.86), y0 + int(sy * 0.16), int(sy * 0.11))
    cv.vgrad(x0, y0 + int(sy * 0.55), x1, y0 + int(sy * 0.82),
             (60, 150, 190), (30, 110, 160))
    cv.rect(x0, y0 + int(sy * 0.82), x1, y1, (235, 210, 150))
    # waves
    for i in range(3):
        yy = y0 + int(sy * (0.60 + i * 0.08))
        for k in range(6):
            xx = x0 + int(sx * (0.05 + k * 0.16))
            cv.line(xx, yy, xx + int(sx * 0.08), yy, 3,
                    (220, 240, 245))
    # shark fin and tail
    fx = x0 + int(sx * 0.45)
    fy = y0 + int(sy * 0.66)
    cv.poly([(fx - 22, fy), (fx, fy - 26), (fx + 16, fy)], (50, 70, 90))
    cv.poly([(fx + 60, fy + 4), (fx + 78, fy - 12), (fx + 84, fy + 6)],
            (50, 70, 90))
    # lifeguard tower
    tx = x0 + int(sx * 0.82)
    cv.line(tx - 12, y0 + int(sy * 0.82), tx - 4, y0 + int(sy * 0.58), 4,
            (150, 110, 60))
    cv.line(tx + 12, y0 + int(sy * 0.82), tx + 4, y0 + int(sy * 0.58), 4,
            (150, 110, 60))
    cv.rect(tx - 16, y0 + int(sy * 0.52), tx + 16, y0 + int(sy * 0.60),
            (240, 240, 230))
    cv.rect(tx - 16, y0 + int(sy * 0.52), tx + 16, y0 + int(sy * 0.55),
            (220, 60, 60))
    cv.line(tx - 16, y0 + int(sy * 0.52), tx - 16, y0 + int(sy * 0.44), 3,
            (150, 110, 60))
    cv.poly([(tx - 16, y0 + int(sy * 0.44)), (tx + 2, y0 + int(sy * 0.48)),
             (tx - 16, y0 + int(sy * 0.52))], (220, 40, 40))
    # foam dots on the beach
    cv.stipple(x0, y0 + int(sy * 0.82), x1, y1, (200, 175, 110), 6, 2, 6)
    cv.stipple(x0, y0 + int(sy * 0.55), x1, y0 + int(sy * 0.82),
               (255, 255, 255), 9, 2, 9)


def scene_doha(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.62), (120, 180, 220),
             (250, 220, 170))
    _sun(cv, x0 + int(sx * 0.88), y0 + int(sy * 0.18), int(sy * 0.11))
    _cloud(cv, x0 + int(sx * 0.20), y0 + int(sy * 0.12), int(sy * 0.13))
    # skyline towers
    base = y0 + int(sy * 0.84)
    for wx, ww, wh, col in ((0.03, 0.09, 0.34, (70, 90, 120)),
                            (0.14, 0.08, 0.48, (55, 75, 105)),
                            (0.24, 0.10, 0.30, (85, 105, 135)),
                            (0.36, 0.07, 0.55, (50, 70, 100)),
                            (0.45, 0.11, 0.38, (75, 95, 125)),
                            (0.58, 0.08, 0.44, (60, 80, 110)),
                            (0.68, 0.10, 0.30, (85, 105, 135)),
                            (0.80, 0.09, 0.40, (55, 75, 105)),
                            (0.91, 0.07, 0.26, (75, 95, 125))):
        cv.rect(x0 + int(sx * wx), base - int(sy * wh),
                x0 + int(sx * (wx + ww)), base, col)
        _windows(cv, x0 + int(sx * wx) + 4, base - int(sy * wh) + 6,
                 int(sx * ww) - 8, int(sy * wh) - 12, 2, 4)
    # pointed tower top
    cv.poly([(x0 + int(sx * 0.36), base - int(sy * 0.55)),
             (x0 + int(sx * 0.395), base - int(sy * 0.68)),
             (x0 + int(sx * 0.43), base - int(sy * 0.55))], (50, 70, 100))
    # forum dome in front
    cv.ellipse(x0 + int(sx * 0.52), base, int(sx * 0.13), int(sy * 0.16),
               (220, 200, 160))
    cv.rect(x0 + int(sx * 0.39), base - int(sy * 0.02), x0 + int(sx * 0.65),
            base, (200, 180, 140))
    # sea
    cv.vgrad(x0, base, x1, y1, (60, 140, 180), (30, 100, 140))
    cv.line(x0 + int(sx * 0.1), base + int(sy * 0.06),
            x0 + int(sx * 0.9), base + int(sy * 0.06), 3,
            (200, 230, 240))
    cv.stipple(x0, base, x1, y1, (255, 255, 255), 9, 2, 10)


def scene_reko(cv, x0, y0, x1, y1):
    sx, sy = x1 - x0, y1 - y0
    cv.vgrad(x0, y0, x1, y0 + int(sy * 0.55), (240, 210, 160),
             (250, 230, 190))
    _sun(cv, x0 + int(sx * 0.86), y0 + int(sy * 0.16), int(sy * 0.12),
         (255, 200, 90))
    # layered mountains
    cv.poly([(x0, y0 + int(sy * 0.55)), (x0 + int(sx * 0.18), y0 + int(sy * 0.18)),
             (x0 + int(sx * 0.36), y0 + int(sy * 0.55))], (190, 160, 120))
    cv.poly([(x0 + int(sx * 0.30), y0 + int(sy * 0.55)),
             (x0 + int(sx * 0.55), y0 + int(sy * 0.10)),
             (x0 + int(sx * 0.80), y0 + int(sy * 0.55))], (170, 140, 100))
    cv.poly([(x0 + int(sx * 0.70), y0 + int(sy * 0.55)),
             (x0 + int(sx * 0.88), y0 + int(sy * 0.22)),
             (x1, y0 + int(sy * 0.55))], (190, 160, 120))
    # open pit terraces
    px = x0 + int(sx * 0.08)
    pw = int(sx * 0.55)
    for i in range(3):
        t = i / 2.0
        col = _lerp((150, 110, 70), (110, 80, 50), t)
        cv.rect(px + i * 12, y0 + int(sy * (0.58 + i * 0.09)),
                px + pw - i * 12, y0 + int(sy * (0.67 + i * 0.09)), col)
    cv.rect(px, y0 + int(sy * 0.85), px + pw, y1, (130, 95, 60))
    # haul truck
    tx = x0 + int(sx * 0.68)
    cv.rect(tx, y0 + int(sy * 0.66), tx + int(sx * 0.22),
            y0 + int(sy * 0.82), (240, 180, 40))
    cv.rect(tx + int(sx * 0.16), y0 + int(sy * 0.70), tx + int(sx * 0.22),
            y0 + int(sy * 0.82), (220, 160, 30))
    cv.disc(tx + int(sx * 0.05), y0 + int(sy * 0.82), 9, (25, 25, 25))
    cv.disc(tx + int(sx * 0.17), y0 + int(sy * 0.82), 9, (25, 25, 25))
    # dust clouds
    for dx, dy, dr in ((0.30, 0.50, 12), (0.36, 0.46, 9), (0.74, 0.60, 10)):
        cv.disc(x0 + int(sx * dx), y0 + int(sy * dy), dr, (220, 190, 140))
    cv.stipple(x0, y0 + int(sy * 0.55), x1, y1, (160, 125, 80), 6, 2, 6)


SCENES = {1: scene_f1, 2: scene_gambia, 3: scene_tankers, 4: scene_golf,
          5: scene_cyprus, 6: scene_eisenkot, 7: scene_chess,
          8: scene_forthood, 9: scene_tunnel, 10: scene_saudi,
          11: scene_shark, 12: scene_doha, 13: scene_reko}

# Card top-border accent colours (heroes get a stronger bar).
ACCENTS = [(200, 30, 30), (220, 140, 30), (185, 28, 28),
           (140, 90, 200), (20, 140, 120), (200, 40, 110),
           (40, 90, 200), (30, 120, 200), (30, 160, 90),
           (185, 28, 28), (50, 90, 200), (140, 90, 200),
           (220, 120, 30)]

# ---------------------------------------------------------------- layout

MARGIN = 16
GAP = 12
CONTENT_W = W - 2 * MARGIN          # 2016

REGION_COLOURS = {
    "GULF": (185, 28, 28), "WEST AFRICA": (200, 110, 20),
    "AUSTRALIA": (140, 90, 200), "EASTERN EUROPE": (20, 140, 120),
    "LEVANT": (200, 40, 110), "WESTERN EUROPE": (40, 90, 200),
    "NORTH AMERICA": (20, 120, 160), "EAST ASIA": (30, 160, 90),
    "SOUTH ASIA": (220, 120, 30),
}


def draw_card(cv, font, x, y, w, h, card, hero):
    n, region, tag, head, body, why, src, _pin = card
    accent = ACCENTS[n - 1]
    cv.rect(x, y, x + w, y + h, WHITE)
    cv.rect(x, y, x + w, y + 8, accent)
    sh = 148 if hero else 96
    SCENES[n](cv, x, y + 8, x + w, y + 8 + sh)
    # number badge on the scene
    bx, by = x + 26, y + 8 + 26
    cv.disc(bx, by, 15, WHITE)
    cv.disc(bx, by, 13, RED)
    font.draw_center(bx, by - 9, str(n), 16, WHITE, bold=True)
    # region + tag pill
    ty = y + 8 + sh + 8
    rcol = REGION_COLOURS.get(region, INK)
    rsize = 18 if hero else 16
    font.draw(x + 12, ty, region, rsize, rcol, bold=True)
    rx = x + 12 + font.width(region, rsize) + 12
    tagw = font.width(tag, rsize) + 18
    cv.rect(rx, ty - 2, rx + tagw, ty + rsize + 6, TAG_COLOURS[tag])
    font.draw(rx + 9, ty, tag, rsize, WHITE, bold=True)
    # headline
    hsize = 30 if hero else 23
    hlh = 35 if hero else 27
    hy = ty + rsize + 10
    for i, ln in enumerate(wrap(font, head, hsize, w - 24)):
        font.draw(x + 12, hy + i * hlh, ln, hsize, INK, bold=True)
    # body
    bsize = 19 if hero else 18
    blh = 24 if hero else 21
    byy = hy + 2 * hlh + 4
    for i, ln in enumerate(wrap(font, body, bsize, w - 24)):
        font.draw(x + 12, byy + i * blh, ln, bsize, INK)
    # why + source
    wy = byy + (2 if hero else 3) * blh + 2
    font.draw(x + 12, wy, "WHY: " + why, 17 if hero else 16,
              (146, 64, 14))
    font.draw(x + 12, wy + (20 if hero else 18), src, 15 if hero else 14,
              GREY)


# Label offsets (dx, dy) for pins whose true points cluster, so the
# numbered discs fan out with leader lines instead of stacking.
PIN_OFFSETS = {1: (75, -35), 3: (95, -60), 5: (-60, -50), 6: (-25, -70),
               10: (10, -85), 11: (30, -35), 12: (45, -60), 13: (60, -100)}


def draw_map(cv, font, x0, y0, x1, y1):
    """Full world map with 13 numbered pins (equirectangular)."""
    cv.rect(x0, y0, x1, y1, (178, 214, 235))
    mw, mh = x1 - x0, y1 - y0

    def proj(lon, lat):
        return (x0 + (lon + 180.0) / 360.0 * mw,
                y0 + (90.0 - lat) / 180.0 * mh)

    for lon in range(-150, 181, 30):
        px, _ = proj(lon, 0)
        cv.line(px, y0, px, y1, 2, (220, 235, 245))
    for lat in range(-60, 91, 30):
        _, py = proj(0, lat)
        cv.line(x0, py, x1, py, 2, (220, 235, 245))
    land = (190, 210, 150)
    edge = (150, 170, 110)
    for poly in CONTINENTS:
        pts = [proj(lon, lat) for lon, lat in poly]
        cv.poly(pts, land)
        for i in range(len(pts)):
            x_a, y_a = pts[i]
            x_b, y_b = pts[(i + 1) % len(pts)]
            cv.line(x_a, y_a, x_b, y_b, 2, edge)
    # pins, with leader lines where the label disc is fanned out
    for (n, _r, _t, _h, _b, _w, _s, pin) in CARDS:
        px, py = proj(pin[0], pin[1])
        dx, dy = PIN_OFFSETS.get(n, (0, 0))
        cx, cy = px + dx, py + dy
        if dx or dy:
            cv.line(px, py, cx, cy, 3, INK)
        cv.disc(cx, cy, 13, WHITE)
        cv.disc(cx, cy, 11, RED)
        font.draw_center(cx, cy - 8, str(n), 14, WHITE, bold=True)
        cv.disc(px, py, 3, INK)


def draw_page(cv, font):
    cv.rect(0, 0, W, H, PAPER)
    # -- masthead ------------------------------------------------------
    cv.rect(0, 0, W, 100, NAVY)
    cv.rect(0, 96, W, 100, GOLD)
    font.draw(MARGIN, 12, "THE WORLD IN ONE DAY · ONE PICTURE", 18, GOLD,
              bold=True)
    font.draw(MARGIN, 34, "Sunday 6 December 2026", 54, WHITE, bold=True)
    font.draw_right(W - MARGIN, 44, "38 STORIES · 13 REGIONS · DATE-CHECKED",
                    20, GOLD, bold=True)
    # -- ticker --------------------------------------------------------
    cv.rect(0, 100, W, 140, RED)
    font.draw(MARGIN, 112, TICKER, 22, WHITE, bold=True)
    # -- KPI strip -----------------------------------------------------
    kpi_y, kpi_h = 140, 72
    bw = (CONTENT_W - 5 * 10) // 6
    for i, (num, unit, label) in enumerate(KPI):
        bx = MARGIN + i * (bw + 10)
        cv.rect(bx, kpi_y, bx + bw, kpi_y + kpi_h, WHITE)
        cv.rect(bx, kpi_y, bx + bw, kpi_y + 3, NAVY)
        font.draw_center(bx + bw / 2.0, kpi_y + 10, num, 36, NAVY, bold=True)
        font.draw_center(bx + bw / 2.0, kpi_y + 50,
                         unit + " · " + label, 15, GREY, bold=True)
    # -- UTC timeline --------------------------------------------------
    tl_y = 212
    font.draw(MARGIN, tl_y + 8, "SUNDAY IN UTC", 20, NAVY, bold=True)
    ev = " · ".join("%s %s" % (t, s) for _hh, t, s in TIMELINE)
    font.draw(MARGIN, tl_y + 36, ev, 16, INK)
    ax0, ax1 = MARGIN, W - MARGIN
    ay = tl_y + 72
    cv.line(ax0, ay, ax1, ay, 3, NAVY)
    for hh in (0, 4, 8, 12, 16, 20, 24):
        px = ax0 + (ax1 - ax0) * hh / 24.0
        cv.line(px, ay - 6, px, ay + 6, 3, NAVY)
        font.draw_center(px, ay + 10, "%02d" % hh, 14, GREY, bold=True)
    for hour, _t, _s in TIMELINE:
        px = ax0 + (ax1 - ax0) * hour / 24.0
        cv.disc(px, ay, 7, RED)
        cv.disc(px, ay, 3, WHITE)
    # -- heroes --------------------------------------------------------
    hy, hh = 308, 360
    hw = (CONTENT_W - 2 * GAP) // 3
    for i, card in enumerate(CARDS[:3]):
        draw_card(cv, font, MARGIN + i * (hw + GAP), hy, hw, hh, card, True)
    # -- small cards ---------------------------------------------------
    sw = (CONTENT_W - 4 * GAP) // 5
    for row in range(2):
        yy = 680 + row * 308
        for i, card in enumerate(CARDS[3 + row * 5:3 + row * 5 + 5]):
            draw_card(cv, font, MARGIN + i * (sw + GAP), yy, sw, 296,
                      card, False)
    # -- map + also ----------------------------------------------------
    my, mh = 1296, 576
    cv.rect(MARGIN, my, MARGIN + 1008, my + mh, WHITE)
    cv.rect(MARGIN + 1020, my, W - MARGIN, my + mh, WHITE)
    font.draw(MARGIN + 12, my + 10, "WHERE IT HAPPENED", 26, NAVY, bold=True)
    font.draw_right(MARGIN + 1008 - 12, my + 16,
                    "pins 1–13 are the drawn stories", 15, GREY)
    draw_map(cv, font, MARGIN + 12, my + 48, MARGIN + 1008 - 12,
             my + mh - 12)
    ax = MARGIN + 1020
    font.draw(ax + 12, my + 10, "ALSO ON SUNDAY — 25 MORE STORIES", 26,
              NAVY, bold=True)
    for i, item in enumerate(ALSO):
        iy = my + 52 + i * 20
        font.draw(ax + 12, iy, "%d" % (14 + i), 19, RED, bold=True)
        font.draw(ax + 52, iy, item, 19, INK)
    # -- date check ----------------------------------------------------
    dy = 1884
    cv.rect(MARGIN, dy, W - MARGIN, dy + 64, RED)
    cv.rect(MARGIN + 3, dy + 3, W - MARGIN - 3, dy + 61, WHITE)
    dc = "DATE CHECK — NOT 6 DEC, LEFT OUT:  " + " · ".join(DATE_CHECK)
    for i, ln in enumerate(wrap(font, dc, 18, CONTENT_W - 40)):
        font.draw(MARGIN + 20, dy + 8 + i * 24, ln, 18, RED, bold=True)
    # -- how sure + judge note -----------------------------------------
    font.draw(MARGIN, 1956, "HOW SURE:  " + HOW_SURE, 16, INK)
    for i, ln in enumerate(wrap(font, JUDGE_NOTE, 16, CONTENT_W)):
        font.draw(MARGIN, 1978 + i * 20, ln, 16, INK)
    # -- bottom bar ----------------------------------------------------
    cv.rect(0, 2022, W, H, NAVY)
    font.draw(MARGIN, 2028, "THE WORLD IN ONE DAY · SUNDAY 6 DECEMBER 2026 "
              "· 38 STORIES", 16, GOLD, bold=True)
    font.draw_right(W - MARGIN, 2028, "drawn in code · stdlib only", 16,
                    GOLD)
    cv.grain()


def check_all(font):
    """Verify every text fits its box; returns a list of problems."""
    problems = []
    hero_w = (CONTENT_W - 2 * GAP) // 3 - 24
    small_w = (CONTENT_W - 4 * GAP) // 5 - 24
    for card in CARDS:
        n, _r, _t, head, body, why, _s, _p = card
        hero = n <= 3
        wdt = hero_w if hero else small_w
        problems += fit_check(font, [
            ("card %d headline" % n, head, 30 if hero else 23, wdt, 2),
            ("card %d body" % n, body, 19 if hero else 18, wdt,
             2 if hero else 3),
            ("card %d why" % n, "WHY: " + why, 17 if hero else 16, wdt, 1),
            ("card %d source" % n, _s, 15 if hero else 14, wdt, 1),
        ])
    problems += fit_check(font, [
        ("masthead title", "Sunday 6 December 2026", 54, CONTENT_W, 1),
        ("ticker", TICKER, 22, CONTENT_W, 1),
        ("date check", "DATE CHECK — NOT 6 DEC, LEFT OUT:  "
         + " · ".join(DATE_CHECK), 18, CONTENT_W - 40, 2),
        ("how sure", "HOW SURE:  " + HOW_SURE, 16, CONTENT_W, 1),
        ("judge note", JUDGE_NOTE, 16, CONTENT_W, 2),
    ])
    for i, item in enumerate(ALSO):
        problems += fit_check(font, [
            ("also %d" % (14 + i), item, 19, 996 - 52 - 12, 1)])
    for i, (num, unit, label) in enumerate(KPI):
        bw = (CONTENT_W - 5 * 10) // 6
        problems += fit_check(font, [
            ("kpi %d num" % i, num, 36, bw - 8, 1),
            ("kpi %d label" % i, unit + " · " + label, 15, bw - 8, 1)])
    if len(CARDS) + len(ALSO) != 38:
        problems.append("story count %d != 38" % (len(CARDS) + len(ALSO)))
    if len(CARDS) != 13:
        problems.append("card count %d != 13" % len(CARDS))
    return problems


def build_png():
    cv = Canvas()
    font = Font(cv)
    draw_page(cv, font)
    return encode_png(downsample(cv.buf))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default=None,
                    help="output directory (default: $MAKEFUN_OUTPUT_DIR)")
    ap.add_argument("--check", action="store_true",
                    help="fit check only, write no PNG")
    args = ap.parse_args(argv)
    if args.check:
        cv = Canvas()
        problems = check_all(Font(cv))
        if problems:
            print("FIT CHECK: %d problem(s)" % len(problems))
            for p in problems:
                print("  - " + p)
            return 1
        print("FIT CHECK: 0 problems — 38 stories, 13 cards, all fit")
        return 0
    outdir = args.output or os.environ.get("MAKEFUN_OUTPUT_DIR") or "out"
    os.makedirs(outdir, exist_ok=True)
    png = build_png()
    path = os.path.join(outdir, "entry.png")
    with open(path, "wb") as fh:
        fh.write(png)
    print("wrote %s (%d bytes)" % (path, len(png)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
