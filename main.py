"""Eight Arms, One Ramen Pot -- a pure-stdlib, deterministic illustration generator.

Draws a square, family-friendly illustration of a focused octopus chef in a
white headband running a busy warm ramen kitchen.  Everything (vector shapes,
lettering, lighting, steam and PNG encoding) is implemented with the Python
standard library only.
"""
import math
import os
import struct
import zlib

W = 1024
H = 1024
SS = 2
BW = W * SS
BH = H * SS
OUT_DIR = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")

# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------
INK = (42, 17, 15)
INK_SOFT = (68, 31, 25)
OCTO = (246, 122, 64)
OCTO_HI = (255, 163, 98)
OCTO_SH = (207, 78, 47)
OCTO_DOT = (218, 88, 52)
SUCKER = (255, 217, 176)
SUCKER_MID = (224, 143, 102)
CREAM = (255, 243, 219)
CREAM_SH = (228, 205, 172)
RED = (196, 54, 42)
RED_DARK = (140, 34, 32)
GOLD = (244, 176, 62)
GOLD_HI = (255, 216, 116)
BROTH = (202, 120, 34)
BROTH_HI = (232, 155, 46)
NOODLE = (255, 232, 164)
NOODLE_SH = (191, 137, 62)
GREEN = (104, 177, 83)
GREEN_HI = (160, 211, 112)
NAVY = (32, 52, 70)
NAVY_HI = (61, 92, 114)
WHITE = (255, 250, 240)


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return (int(round(lerp(c1[0], c2[0], t))),
            int(round(lerp(c1[1], c2[1], t))),
            int(round(lerp(c1[2], c2[2], t))))


def catmull(points, seg=10):
    """Smooth Catmull-Rom curve through control points."""
    if len(points) < 2:
        return list(points)
    p = [points[0]] + list(points) + [points[-1]]
    out = []
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = p[i - 1], p[i], p[i + 1], p[i + 2]
        for s in range(seg):
            t = s / seg
            t2 = t * t
            t3 = t2 * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                       (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                       (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                       (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                       (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(points[-1])
    return out


def rot_pt(x, y, cx, cy, deg, sx=1.0, sy=1.0):
    a = math.radians(deg)
    ca, sa = math.cos(a), math.sin(a)
    x *= sx
    y *= sy
    return (cx + x * ca - y * sa, cy + x * sa + y * ca)


def ell_poly(cx, cy, rx, ry, rot=0.0, n=None):
    if n is None:
        n = max(24, int(max(rx, ry) * 0.85))
    pts = []
    a = math.radians(rot)
    ca, sa = math.cos(a), math.sin(a)
    for i in range(n):
        th = 2.0 * math.pi * i / n
        x, y = rx * math.cos(th), ry * math.sin(th)
        pts.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return pts


def rrect_poly(cx, cy, w, h, r, rot=0.0):
    pts = []
    r = min(r, w * 0.5, h * 0.5)
    corners = [(-w / 2 + r, -h / 2 + r, 180, 270),
               (w / 2 - r, -h / 2 + r, 270, 360),
               (w / 2 - r, h / 2 - r, 0, 90),
               (-w / 2 + r, h / 2 - r, 90, 180)]
    for ox, oy, a0, a1 in corners:
        steps = max(4, int(r * 0.9))
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            pts.append(rot_pt(ox + r * math.cos(a), oy + r * math.sin(a), cx, cy, rot))
    return pts


def rect_poly(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def star_poly(cx, cy, r1, r2, n=8, rot=0.0):
    pts = []
    for i in range(n * 2):
        a = math.radians(rot + i * 180.0 / n)
        r = r1 if i % 2 == 0 else r2
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


# ---------------------------------------------------------------------------
# Scanline canvas (rendered at 2x, later averaged down)
# ---------------------------------------------------------------------------
class Canvas:
    def __init__(self):
        self.buf = bytearray(BW * BH * 3)

    def fill_poly(self, poly, color, alpha=1.0):
        if not poly:
            return
        pts = [(p[0] * SS, p[1] * SS) for p in poly]
        ys = [p[1] for p in pts]
        ymin = max(0, int(math.floor(min(ys))))
        ymax = min(BH - 1, int(math.ceil(max(ys))) - 1)
        if ymax < ymin:
            return
        edges = []
        n = len(pts)
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            if y0 == y1:
                continue
            if y0 > y1:
                x0, y0, x1, y1 = x1, y1, x0, y0
            edges.append((x0, y0, (x1 - x0) / (y1 - y0), y1))
        if not edges:
            return
        buf = self.buf
        stride = BW * 3
        r, g, b = color
        if alpha >= 0.999:
            col = bytes((r, g, b))
            for yi in range(ymin, ymax + 1):
                yc = yi + 0.5
                xs = []
                for x0, y0, slope, y1 in edges:
                    if y0 <= yc < y1:
                        xs.append(x0 + (yc - y0) * slope)
                if len(xs) < 2:
                    continue
                xs.sort()
                row = yi * stride
                for k in range(0, len(xs) - 1, 2):
                    xa = int(math.ceil(xs[k] - 0.5))
                    xb = int(math.ceil(xs[k + 1] - 0.5))
                    if xa < 0:
                        xa = 0
                    if xb > BW:
                        xb = BW
                    if xb > xa:
                        off = row + xa * 3
                        buf[off:off + (xb - xa) * 3] = col * (xb - xa)
        else:
            a = int(round(clamp(alpha) * 255))
            inv = 255 - a
            for yi in range(ymin, ymax + 1):
                yc = yi + 0.5
                xs = []
                for x0, y0, slope, y1 in edges:
                    if y0 <= yc < y1:
                        xs.append(x0 + (yc - y0) * slope)
                if len(xs) < 2:
                    continue
                xs.sort()
                row = yi * stride
                for k in range(0, len(xs) - 1, 2):
                    xa = max(0, int(math.ceil(xs[k] - 0.5)))
                    xb = min(BW, int(math.ceil(xs[k + 1] - 0.5)))
                    if xb <= xa:
                        continue
                    off = row + xa * 3
                    end = row + xb * 3
                    for j in range(off, end, 3):
                        buf[j] = (buf[j] * inv + r * a) // 255
                        buf[j + 1] = (buf[j + 1] * inv + g * a) // 255
                        buf[j + 2] = (buf[j + 2] * inv + b * a) // 255

    def ellipse(self, cx, cy, rx, ry, color, rot=0.0, alpha=1.0, n=None):
        self.fill_poly(ell_poly(cx, cy, rx, ry, rot, n), color, alpha)

    def circle(self, cx, cy, r, color, alpha=1.0):
        self.ellipse(cx, cy, r, r, color, 0.0, alpha, n=max(14, int(r * 2.2)))

    def stroke(self, pts, width, color, alpha=1.0, caps=True):
        if len(pts) < 2:
            return
        if len(pts) == 2:
            pts = [pts[0], ((pts[0][0] + pts[1][0]) * 0.5, (pts[0][1] + pts[1][1]) * 0.5), pts[1]]
        n = len(pts)
        left, right = [], []
        for i in range(n):
            if i == 0:
                tx, ty = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
            elif i == n - 1:
                tx, ty = pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1]
            else:
                tx, ty = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
            ln = math.hypot(tx, ty) or 1.0
            nx, ny = -ty / ln, tx / ln
            hw = width * 0.5
            left.append((pts[i][0] + nx * hw, pts[i][1] + ny * hw))
            right.append((pts[i][0] - nx * hw, pts[i][1] - ny * hw))
        self.fill_poly(left + right[::-1], color, alpha)
        if caps:
            self.circle(pts[0][0], pts[0][1], width * 0.5, color, alpha)
            self.circle(pts[-1][0], pts[-1][1], width * 0.5, color, alpha)

    def ribbon(self, pts, widths, color, alpha=1.0, caps=True):
        if len(pts) < 2:
            return
        n = len(pts)
        left, right = [], []
        for i in range(n):
            if i == 0:
                tx, ty = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
            elif i == n - 1:
                tx, ty = pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1]
            else:
                tx, ty = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
            ln = math.hypot(tx, ty) or 1.0
            nx, ny = -ty / ln, tx / ln
            hw = widths[i] * 0.5
            left.append((pts[i][0] + nx * hw, pts[i][1] + ny * hw))
            right.append((pts[i][0] - nx * hw, pts[i][1] - ny * hw))
        self.fill_poly(left + right[::-1], color, alpha)
        if caps:
            self.circle(pts[0][0], pts[0][1], widths[0] * 0.5, color, alpha)
            self.circle(pts[-1][0], pts[-1][1], widths[-1] * 0.5, color, alpha)


# ---------------------------------------------------------------------------
# Background (analytic warm wall + counter gradient, rendered at 1024)
# ---------------------------------------------------------------------------
def make_background():
    # The wall/counter lighting is a low-frequency gradient, so compute it at
    # 512x512 and expand 2x.  This is mathematically the same smooth lighting
    # but four times cheaper than evaluating every 1024-space pixel.
    SW = W // 2
    SH = H // 2
    buf = bytearray(W * H * 3)
    out_row = bytearray(W * 3)
    for sy in range(SH):
        y = sy * 2.0
        src = bytearray(SW * 3)
        idx = 0
        wall = y < 700.0
        if wall:
            t = y / 700.0
            br = 27.0 + 39.0 * t
            bg = 13.0 + 15.0 * t
            bb = 24.0 - 5.0 * t
            vy = (y - 360.0) / 760.0
        else:
            t = (y - 700.0) / 324.0
            br = 96.0 - 48.0 * t
            bg = 46.0 - 25.0 * t
            bb = 28.0 - 13.0 * t
        for sx in range(SW):
            x = sx * 2.0
            if wall:
                r, g, b = br, bg, bb
                # central warm glow
                dx = x - 512.0
                dy = y - 330.0
                q = 1.0 - (dx * dx * 0.75 + dy * dy) / (620.0 * 620.0)
                if q > 0.0:
                    q *= q
                    r += 128.0 * q
                    g += 56.0 * q
                    b += 20.0 * q
                dx = x - 512.0
                dy = y - 260.0
                q = 1.0 - (dx * dx + dy * dy) / (300.0 * 300.0)
                if q > 0.0:
                    q *= q
                    r += 110.0 * q
                    g += 58.0 * q
                    b += 26.0 * q
                # lantern halos
                dx = x - 120.0
                dy = y - 122.0
                q = 1.0 - (dx * dx + dy * dy) / (300.0 * 300.0)
                if q > 0.0:
                    q *= q
                    r += 130.0 * q
                    g += 76.0 * q
                    b += 24.0 * q
                dx = x - 902.0
                dy = y - 100.0
                q = 1.0 - (dx * dx + dy * dy) / (300.0 * 300.0)
                if q > 0.0:
                    q *= q
                    r += 130.0 * q
                    g += 76.0 * q
                    b += 24.0 * q
                vx = (x - 512.0) / 620.0
                vig = 1.0 - 0.34 * (vx * vx + vy * vy)
                if vig < 0.55:
                    vig = 0.55
                r *= vig
                g *= vig
                b *= vig
            else:
                r, g, b = br, bg, bb
                dx = x - 512.0
                dy = (y - 850.0) * 1.35
                q = 1.0 - (dx * dx + dy * dy) / (430.0 * 430.0)
                if q > 0.0:
                    q *= q
                    r += 72.0 * q
                    g += 36.0 * q
                    b += 12.0 * q
                dx = x - 120.0
                dy = (y - 700.0) * 1.1
                q = 1.0 - (dx * dx + dy * dy) / (360.0 * 360.0)
                if q > 0.0:
                    q = q * q * 0.55
                    r += 65.0 * q
                    g += 36.0 * q
                    b += 12.0 * q
                dx = x - 902.0
                q = 1.0 - (dx * dx + dy * dy) / (360.0 * 360.0)
                if q > 0.0:
                    q = q * q * 0.55
                    r += 65.0 * q
                    g += 36.0 * q
                    b += 12.0 * q
            src[idx] = 0 if r < 0 else 255 if r > 255 else int(r)
            src[idx + 1] = 0 if g < 0 else 255 if g > 255 else int(g)
            src[idx + 2] = 0 if b < 0 else 255 if b > 255 else int(b)
            idx += 3
        # expand 512 -> 1024 (two identical fine rows, each pixel doubled)
        out_row[0::6] = src[0::3]
        out_row[1::6] = src[1::3]
        out_row[2::6] = src[2::3]
        out_row[3::6] = src[0::3]
        out_row[4::6] = src[1::3]
        out_row[5::6] = src[2::3]
        o = (2 * sy) * W * 3
        buf[o:o + W * 3] = out_row
        buf[o + W * 3:o + 2 * W * 3] = out_row
    return buf


def upscale_to_canvas(small):
    c = Canvas()
    buf = c.buf
    rowlen = BW * 3
    src_stride = W * 3
    for y in range(H):
        src = small[y * src_stride:(y + 1) * src_stride]
        row = bytearray(rowlen)
        row[0::6] = src[0::3]
        row[1::6] = src[1::3]
        row[2::6] = src[2::3]
        row[3::6] = src[0::3]
        row[4::6] = src[1::3]
        row[5::6] = src[2::3]
        o0 = (2 * y) * rowlen
        buf[o0:o0 + rowlen] = row
        buf[o0 + rowlen:o0 + 2 * rowlen] = row
    return c


# ---------------------------------------------------------------------------
# Bitmap letters (hand-built 5x7, drawn as vector blocks)
# ---------------------------------------------------------------------------
FONT = {
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
}


def draw_text(c, text, x, y, cell, color, spacing=1.2, vertical=False, alpha=1.0):
    """Draw text with top-left (or stacked) in 1024-space blocks."""
    for ch in text:
        if ch == " ":
            if vertical:
                y += cell * 8 * spacing
            else:
                x += cell * 4 * spacing
            continue
        glyph = FONT.get(ch)
        if glyph is None:
            continue
        for ry, row in enumerate(glyph):
            for rx, bit in enumerate(row):
                if bit == "1":
                    c.fill_poly(rect_poly(x + rx * cell, y + ry * cell,
                                          x + (rx + 1) * cell, y + (ry + 1) * cell),
                                color, alpha)
        if vertical:
            y += cell * 8 * spacing
        else:
            x += cell * 6 * spacing
    return x, y


# ---------------------------------------------------------------------------
# Background props
# ---------------------------------------------------------------------------
def draw_planks(c):
    # vertical wooden wall boards; deliberately low contrast so hero pops
    for i, x in enumerate((86, 214, 342, 470, 598, 726, 854, 962)):
        pts = [(x + 3 * math.sin(y * 0.011 + i * 1.7), y) for y in range(0, 701, 70)]
        c.stroke(pts, 4.0, (30, 13, 13), alpha=0.55)
        c.stroke([(px + 6, py) for px, py in pts], 2.2, (120, 62, 36), alpha=0.28)
    # a few short wood-grain curls
    grains = [(34, 178, 66), (238, 208, 58), (300, 540, 74), (706, 552, 60),
              (912, 524, 50), (32, 392, 36), (954, 420, 34), (268, 128, 42)]
    for gx, gy, gl in grains:
        pts = [(gx + gl * t, gy + 5 * math.sin(t * 7.0 + gx * 0.03)) for t in (0, 0.25, 0.5, 0.75, 1.0)]
        c.stroke(catmull(pts, 5), 3.0, (112, 57, 35), alpha=0.35)


def draw_noren(c):
    # hanging shop curtain (noren) across the top centre
    c.stroke([(296, 22), (724, 22)], 13, (36, 16, 14))
    c.stroke([(300, 19), (720, 19)], 5, (120, 60, 34), alpha=0.8)
    panels = [(308, 440), (448, 578), (586, 716)]
    for k, (x0, x1) in enumerate(panels):
        wave = 4 * math.sin(k * 1.3)
        poly = [(x0, 28), (x1, 28), (x1 + wave, 96), (x1 - 16, 108 + wave),
                ((x0 + x1) / 2, 112 + wave), (x0 + 16, 108 - wave), (x0 - wave, 96)]
        c.fill_poly([(x + 4, y + 4) for x, y in poly], (22, 10, 13), alpha=0.5)
        c.fill_poly(poly, RED_DARK)
    for k, (x0, x1) in enumerate(panels):
        wave = 4 * math.sin(k * 1.3)
        poly = [(x0 + 4, 33), (x1 - 4, 33), (x1 + wave - 4, 98), (x1 - 19, 104 + wave),
                ((x0 + x1) / 2, 107 + wave), (x0 + 19, 104 - wave), (x0 - wave + 4, 98)]
        c.fill_poly(poly, (158, 44, 36))
        # top highlight band and lower fold shadow
        c.fill_poly([(x0 + 6, 34), (x1 - 6, 34), (x1 - 8, 48), (x0 + 8, 48)], (190, 60, 45), alpha=0.7)
        c.fill_poly([(x0, 94), (x1, 92), (x1 - 16, 106), ((x0 + x1) / 2, 109), (x0 + 16, 105)],
                    (105, 27, 29), alpha=0.75)
    # curtain folds
    for x in (376, 512, 650):
        c.stroke([(x, 40), (x + 3, 70), (x - 1, 102)], 5, (116, 31, 31), alpha=0.55)
    # little bowl emblem on the left panel
    cx, cy = 372, 75
    c.ellipse(cx, cy, 28, 8, CREAM, alpha=0.95)
    c.fill_poly([(cx - 26, cy), (cx + 26, cy), (cx + 15, cy + 21), (cx - 15, cy + 21)], CREAM, 0.95)
    c.ellipse(cx, cy + 19, 16, 5, CREAM, alpha=0.95)
    for dx in (-11, 0, 11):
        c.stroke([(cx + dx, cy - 10), (cx + dx + 4, cy - 20), (cx + dx - 2, cy - 30)],
                 4.5, CREAM, alpha=0.9)
    # RAMEN lettering across the centre
    draw_text(c, "RAMEN", 424, 54, 5.5, CREAM, spacing=1.16)
    # right panel: little wave marks
    for i in range(3):
        y = 62 + i * 14
        pts = [(654 + t * 54, y + 4 * math.sin(t * math.pi * 2 + i)) for t in (0, 0.25, 0.5, 0.75, 1.0)]
        c.stroke(catmull(pts, 4), 4.0, CREAM, alpha=0.65)


def draw_lantern(c, cx, cy, rx, ry, mark):
    # hanging string
    c.stroke([(cx, 0), (cx + 2, cy - ry - 22)], 4.5, (31, 14, 13))
    c.ellipse(cx, cy + 4, rx + 7, ry + 7, INK)
    c.ellipse(cx, cy + 2, rx, ry, (238, 132, 42))
    c.ellipse(cx - 2, cy - 1, rx - 6, ry - 6, (252, 174, 62))
    c.ellipse(cx - 9, cy - 11, rx - 24, ry - 28, (255, 214, 102))
    c.ellipse(cx - 15, cy - 22, rx - 36, ry - 40, (255, 239, 164))
    # paper ribs
    for dy in (-38, -19, 0, 19, 38):
        half = rx * math.sqrt(max(0.0, 1.0 - (dy / ry) ** 2)) - 5
        if half <= 4:
            continue
        pts = [(cx + t * half, cy + dy + 5 * (1 - t * t) * (-1 if dy < 0 else 0.2)) for t in (-1, -0.5, 0, 0.5, 1)]
        c.stroke(catmull(pts, 4), 3.4, (205, 97, 31), alpha=0.72)
    # caps
    for sy in (-1, 1):
        cap = rrect_poly(cx, cy + sy * (ry + 2), 56, 15, 6)
        c.fill_poly(cap, INK_SOFT)
        c.fill_poly(rrect_poly(cx, cy + sy * (ry + 2) - 2, 42, 6, 3), (166, 86, 42), alpha=0.8)
    # tassel
    c.stroke([(cx, cy + ry + 9), (cx - 2, cy + ry + 34)], 6, (198, 54, 40))
    c.circle(cx - 2, cy + ry + 37, 6.5, (240, 183, 72))
    # painted red mark
    if mark == 0:
        # little red ramen-bowl shop crest
        c.ellipse(cx, cy - 2, 22, 6.5, RED, alpha=0.94)
        c.fill_poly([(cx - 21, cy), (cx + 21, cy), (cx + 13, cy + 20), (cx - 13, cy + 20)], RED, 0.94)
        c.ellipse(cx, cy + 18, 12, 4.5, RED, 0.94)
        c.stroke([(cx - 12, cy + 8), (cx + 12, cy + 8)], 3.5, (255, 224, 158), alpha=0.9)
        for dx in (-10, 0, 10):
            c.stroke(catmull([(cx + dx, cy - 10), (cx + dx + 4, cy - 20), (cx + dx - 2, cy - 29)], 5),
                     4.5, RED, alpha=0.9)
    else:
        c.stroke([(cx - 15, cy - 8), (cx, cy - 20), (cx + 15, cy - 8)], 6, RED, alpha=0.92)
        c.stroke([(cx - 13, cy + 2), (cx + 13, cy + 2)], 6, RED, alpha=0.92)
        c.stroke([(cx, cy - 4), (cx, cy + 15)], 6, RED, alpha=0.92)
        c.stroke([(cx - 12, cy + 12), (cx + 12, cy + 12)], 5, RED, alpha=0.92)


def draw_left_shelf(c):
    # wooden shelf with stacked bowls and a bottle, left back wall
    c.fill_poly([(10, 452), (200, 452), (200, 470), (10, 470)], (35, 16, 14))
    c.fill_poly([(12, 443), (198, 443), (198, 455), (12, 455)], (146, 76, 42))
    c.fill_poly([(16, 443), (194, 443), (194, 448), (16, 448)], (203, 118, 62), alpha=0.8)
    c.fill_poly([(28, 470), (42, 470), (36, 500)], (43, 20, 16))
    c.fill_poly([(168, 470), (182, 470), (176, 500)], (43, 20, 16))
    # stacked bowls
    for i in range(3):
        y = 441 - i * 15
        c.ellipse(62, y + 5, 36, 17, INK)
        c.fill_poly([(27, y), (97, y), (85, y + 17), (39, y + 17)], (226, 203, 170))
        c.ellipse(62, y, 35, 10, (250, 233, 204))
        c.ellipse(62, y + 2, 27, 6, (108, 35, 30))
        c.fill_poly([(32, y + 9), (92, y + 9), (88, y + 14), (36, y + 14)], (185, 52, 40), alpha=0.9)
    # bottle
    c.fill_poly(rrect_poly(146, 414, 34, 44, 9), INK)
    c.fill_poly(rrect_poly(146, 414, 27, 37, 7), (75, 49, 38))
    c.fill_poly(rrect_poly(148, 420, 18, 20, 3), (233, 211, 174))
    c.fill_poly([(138, 386), (154, 386), (154, 399), (158, 404), (134, 404), (138, 399)], INK)
    c.fill_poly([(141, 388), (151, 388), (151, 398), (155, 402), (137, 402), (141, 398)], (128, 93, 66))
    c.fill_poly(rrect_poly(146, 380, 18, 8, 3), (196, 61, 43))
    # small jar
    c.fill_poly(rrect_poly(102, 428, 26, 24, 6), INK)
    c.fill_poly(rrect_poly(102, 428, 20, 18, 5), (188, 60, 42))
    c.fill_poly(rrect_poly(102, 418, 20, 7, 3), (224, 196, 150))


def draw_menu_tag(c):
    # paper menu hanging on the right wall
    c.fill_poly([(942, 302), (1004, 294), (1008, 406), (948, 414)], INK)
    c.fill_poly([(946, 304), (1002, 297), (1005, 403), (951, 410)], (244, 225, 188))
    c.fill_poly([(946, 304), (1002, 297), (1002, 311), (947, 318)], (174, 48, 38))
    c.stroke([(958, 326), (998, 320)], 5, (93, 45, 32))
    for i in range(3):
        c.stroke([(957, 342 + i * 14), (990 - (i % 2) * 13, 337 + i * 14)], 5, (112, 58, 38), alpha=0.8)
    c.ellipse(982, 392, 13, 13, (184, 52, 40))
    c.stroke([(966, 288), (974, 300)], 3, (45, 22, 17))
    c.stroke([(992, 282), (988, 297)], 3, (45, 22, 17))


def draw_counter_details(c):
    # counter lip at the back edge, then wood grain streaks in the foreground
    c.fill_poly([(0, 696), (1024, 696), (1024, 714), (0, 714)], (34, 15, 13))
    c.fill_poly([(0, 692), (1024, 692), (1024, 704), (0, 704)], (158, 82, 44))
    c.fill_poly([(0, 692), (1024, 692), (1024, 698), (0, 698)], (226, 139, 74), alpha=0.85)
    # perspective-ish wood grain boards
    for y, alpha in ((756, 0.35), (824, 0.30), (902, 0.33), (974, 0.38)):
        pts = [(x, y + 7 * math.sin(x * 0.011 + y * 0.1) + 2 * math.sin(x * 0.031)) for x in range(0, 1025, 64)]
        c.stroke(catmull(pts, 3), 4.0, (40, 17, 13), alpha=alpha)
    # a few light grain arcs
    for gx, gy, gl in ((70, 830, 150), (790, 840, 170), (130, 948, 120), (820, 950, 140)):
        pts = [(gx + gl * t, gy + 5 * math.sin(t * math.pi * 2 + gx)) for t in (0, 0.25, 0.5, 0.75, 1.0)]
        c.stroke(catmull(pts, 5), 3.2, (196, 111, 59), alpha=0.35)
    # front bottom edge
    c.fill_poly([(0, 998), (1024, 998), (1024, 1024), (0, 1024)], (28, 12, 12), alpha=0.75)
    c.fill_poly([(0, 994), (1024, 994), (1024, 1002), (0, 1002)], (131, 65, 37), alpha=0.7)


# ---------------------------------------------------------------------------
# Octopus
# ---------------------------------------------------------------------------
def arm(c, ctrl, w0, w1, hi_side=1, sucker_side=-1, suckers=True, ow=9.0,
        base=OCTO, hi=OCTO_HI, sh=OCTO_SH, outline=INK, seg=12):
    pts = catmull(ctrl, seg)
    n = len(pts)
    ws = [lerp(w0, w1, i / (n - 1)) for i in range(n)]
    # gently bulbous hand end
    for i in range(n):
        t = i / (n - 1)
        if t > 0.78:
            ws[i] *= 1.0 + 0.22 * math.sin((t - 0.78) / 0.22 * math.pi)
    c.ribbon(pts, [w + ow for w in ws], outline, caps=True)
    c.ribbon(pts, ws, base, caps=True)
    # normals
    normals = []
    for i in range(n):
        if i == 0:
            tx, ty = pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]
        elif i == n - 1:
            tx, ty = pts[-1][0] - pts[-2][0], pts[-1][1] - pts[-2][1]
        else:
            tx, ty = pts[i + 1][0] - pts[i - 1][0], pts[i + 1][1] - pts[i - 1][1]
        ln = math.hypot(tx, ty) or 1.0
        normals.append((-ty / ln, tx / ln))
    # shade along underside, highlight along light side
    sh_pts = [(p[0] + nr[0] * (-hi_side) * ws[i] * 0.24, p[1] + nr[1] * (-hi_side) * ws[i] * 0.24)
              for i, (p, nr) in enumerate(zip(pts, normals))]
    c.ribbon(sh_pts, [w * 0.34 for w in ws], sh, caps=True)
    hi_pts = [(p[0] + nr[0] * hi_side * ws[i] * 0.23, p[1] + nr[1] * hi_side * ws[i] * 0.23)
              for i, (p, nr) in enumerate(zip(pts, normals))]
    c.ribbon(hi_pts, [w * 0.24 for w in ws], hi, alpha=0.9, caps=True)
    if suckers:
        for t in (0.10, 0.19, 0.28, 0.37, 0.46, 0.55, 0.64, 0.73, 0.82, 0.90):
            idx = min(n - 2, int(t * (n - 1)))
            p = pts[idx]
            nr = normals[idx]
            px = p[0] + nr[0] * sucker_side * ws[idx] * 0.25
            py = p[1] + nr[1] * sucker_side * ws[idx] * 0.25
            r = max(2.8, ws[idx] * 0.075)
            c.circle(px, py, r + 1.8, outline)
            c.circle(px, py, r, SUCKER)
            c.circle(px, py, r * 0.42, SUCKER_MID)
    return pts


def draw_octopus_head(c):
    # merged mantle + torso silhouette: outlines first, fills second (no seam)
    c.ellipse(512, 470, 163, 127, INK)
    c.ellipse(512, 322, 190, 183, INK)
    c.ellipse(512, 470, 154, 118, OCTO)
    c.ellipse(512, 322, 181, 174, OCTO)

    # torso shading
    c.ellipse(555, 492, 118, 88, OCTO_SH, alpha=0.75)
    c.ellipse(470, 468, 120, 80, OCTO, alpha=0.65)
    # head shadow lower-right and warm rim light lower-left
    c.ellipse(556, 390, 145, 122, OCTO_SH, alpha=0.62)
    c.ellipse(510, 330, 166, 150, OCTO, alpha=0.72)
    c.ellipse(430, 232, 100, 58, OCTO_HI, rot=-22, alpha=0.92)
    c.ellipse(412, 214, 56, 26, (255, 191, 128), rot=-22, alpha=0.95)
    # rim light along left edge
    c.ellipse(357, 330, 17, 116, (255, 184, 118), rot=7, alpha=0.7)
    # warm rim light on the right, cast by the right-hand lantern
    c.ellipse(674, 334, 14, 86, (255, 176, 108), rot=-8, alpha=0.62)
    c.ellipse(666, 270, 9, 38, (255, 205, 146), rot=-8, alpha=0.55)
    # mantle spots
    for sx, sy, rx, ry in ((424, 207, 16, 11), (472, 190, 19, 12), (530, 184, 14, 9),
                           (578, 192, 20, 12), (624, 212, 14, 10), (398, 248, 11, 8),
                           (648, 252, 12, 8)):
        c.ellipse(sx, sy, rx, ry, OCTO_DOT, rot=-12, alpha=0.62)
        c.ellipse(sx - rx * 0.25, sy - ry * 0.3, rx * 0.42, ry * 0.35, (255, 178, 112), alpha=0.5)

    # ---- headband: white with red stripe, tails flying to upper-left ----
    # tails behind the band and knot
    for ctrl, w0, w1 in (
        ([(336, 282), (300, 240), (266, 208), (222, 186)], 36, 13),
        ([(336, 296), (298, 300), (260, 286), (218, 258)], 32, 12),
    ):
        pts = catmull(ctrl, 12)
        n = len(pts)
        ws = [lerp(w0, w1, i / (n - 1)) for i in range(n)]
        c.ribbon(pts, [w + 9 for w in ws], INK, caps=True)
        c.ribbon(pts, ws, CREAM, caps=True)
        mid = [(pts[i][0], pts[i][1]) for i in range(n)]
        c.ribbon(mid, [max(3.0, w * 0.30) for w in ws], (214, 66, 48), caps=False)
        # cream highlight on the upper edge
        c.stroke([(pts[i][0], pts[i][1] - ws[i] * 0.22) for i in range(2, n, 2)], 3.0, WHITE, alpha=0.65)

    def band_edges(x):
        u = (x - 512.0) / 180.0
        u = clamp(u, -1.0, 1.0)
        top = 228 + 40 * u * u
        bot = 286 + 30 * u * u
        return top, bot

    xs = [332 + i * (360.0 / 24) for i in range(25)]
    top_pts = [(x, band_edges(x)[0]) for x in xs]
    bot_pts = [(x, band_edges(x)[1]) for x in xs]
    outline_poly = ([(x, band_edges(x)[0] - 4.5) for x in xs] +
                    [(x, band_edges(x)[1] + 4.5) for x in reversed(xs)])
    c.fill_poly(outline_poly, INK)
    band_poly = top_pts + list(reversed(bot_pts))
    c.fill_poly(band_poly, CREAM)
    # soft shaded lower band
    low_pts = [(x, band_edges(x)[1] - 15) for x in xs]
    c.fill_poly(low_pts + list(reversed(bot_pts)), CREAM_SH, alpha=0.85)
    # red stripe down the middle
    mid_top = [(x, (band_edges(x)[0] + band_edges(x)[1]) * 0.5 - 7) for x in xs]
    mid_bot = [(x, (band_edges(x)[0] + band_edges(x)[1]) * 0.5 + 8) for x in xs]
    c.fill_poly(mid_top + list(reversed(mid_bot)), (212, 62, 46))
    # fold marks
    for fx in (424, 512, 602):
        c.stroke([(fx, band_edges(fx)[0] + 10), (fx - 3, band_edges(fx)[1] - 9)], 4.0, (166, 132, 104), alpha=0.65)
    c.stroke([(top_pts[3][0], top_pts[3][1] + 7), (top_pts[-4][0], top_pts[-4][1] + 7)], 4.0, WHITE, alpha=0.7)
    # end tuck on the right
    c.ellipse(690, 286, 12, 27, INK)
    c.ellipse(690, 286, 7, 21, CREAM_SH)

    # knot on left side
    c.ellipse(334, 292, 27, 30, INK, rot=-18)
    c.ellipse(334, 292, 21, 24, CREAM, rot=-18)
    c.ellipse(347, 284, 18, 22, INK, rot=24)
    c.ellipse(347, 284, 12, 16, CREAM, rot=24)
    c.stroke([(325, 284), (341, 300)], 6.5, (212, 62, 46))
    c.stroke([(340, 274), (353, 293)], 5.0, (212, 62, 46))
    c.stroke([(322, 285), (330, 276)], 4.0, WHITE, alpha=0.8)

    # ---- face ----
    # soft blush
    c.ellipse(400, 447, 33, 18, (238, 92, 66), rot=-8, alpha=0.62)
    c.ellipse(624, 447, 33, 18, (238, 92, 66), rot=8, alpha=0.62)
    c.ellipse(393, 442, 12, 6, (255, 166, 128), rot=-10, alpha=0.55)
    c.ellipse(631, 442, 12, 6, (255, 166, 128), rot=10, alpha=0.55)

    # eyes
    for ex, dx, inward in ((442, 4, 1), (582, 4, -1)):
        ey = 372
        c.ellipse(ex, ey, 48, 53, INK)
        c.ellipse(ex, ey, 41, 46, (255, 248, 232))
        c.ellipse(ex, ey + 8, 34, 36, (245, 226, 197), alpha=0.75)
        c.ellipse(ex, ey - 3, 39, 41, (255, 252, 241))
        # iris & pupil looking down toward the ramen
        ix, iy = ex + dx, ey + 8
        c.ellipse(ix, iy, 27, 32, (66, 29, 22))
        c.ellipse(ix, iy + 1, 21, 26, (166, 82, 40))
        c.ellipse(ix, iy + 2, 14, 19, (26, 12, 13))
        c.ellipse(ix - 9, iy - 12, 9, 12, WHITE)
        c.ellipse(ix + 8, iy + 11, 5, 6, (255, 230, 187), alpha=0.9)
        # upper lid and lower lid hint
        c.stroke([(ex - 39, ey - 28), (ex - 18, ey - 45), (ex + 14, ey - 45), (ex + 39, ey - 28)],
                 7.0, INK)
        c.stroke([(ex - 33, ey + 38), (ex, ey + 47), (ex + 33, ey + 38)], 4.0, (154, 62, 42), alpha=0.75)

    # determined eyebrows (inner ends lower)
    c.stroke(catmull([(388, 314), (424, 316), (466, 335)], 8), 18.0, INK)
    c.stroke(catmull([(636, 314), (600, 316), (558, 335)], 8), 18.0, INK)
    c.stroke([(397, 310), (432, 314)], 5.0, (108, 45, 34), alpha=0.8)
    c.stroke([(627, 310), (592, 314)], 5.0, (108, 45, 34), alpha=0.8)

    # little chef moustache
    c.stroke(catmull([(512, 426), (492, 424), (475, 432), (466, 422)], 8), 7.5, (86, 33, 24))
    c.stroke(catmull([(512, 426), (532, 424), (549, 432), (558, 422)], 8), 7.5, (86, 33, 24))
    c.circle(512, 427, 5.5, (86, 33, 24))

    # open, cheerful focused mouth
    c.ellipse(512, 462, 28, 20, INK)
    c.fill_poly([(487, 454), (537, 454), (528, 446), (496, 446)], OCTO)
    c.ellipse(512, 472, 16, 9, (240, 118, 104))
    c.stroke([(486, 451), (500, 445), (524, 445), (538, 451)], 5.0, INK)
    c.stroke([(477, 449), (467, 443)], 5.0, INK)
    c.stroke([(547, 449), (557, 443)], 5.0, INK)

    # focus sweat drop at right temple
    c.fill_poly([(653, 323), (667, 350), (662, 367), (651, 374), (640, 367), (636, 350)], INK)
    c.fill_poly([(653, 329), (664, 350), (660, 363), (651, 369), (643, 363), (640, 350)], (176, 226, 240))
    c.ellipse(647, 349, 4, 7, WHITE, rot=-15, alpha=0.9)


# ---------------------------------------------------------------------------
# Props
# ---------------------------------------------------------------------------
def draw_order_ticket(c):
    cx, cy, deg = 198, 292, -8
    shadow = [rot_pt(px + 6, py + 8, 0, 0, deg) for px, py in
              [(-48, -64), (48, -64), (48, 64), (-48, 64)]]
    c.fill_poly([(cx + x, cy + y) for x, y in shadow], (25, 11, 11), alpha=0.4)
    outer = rrect_poly(cx, cy, 96, 128, 8, deg)
    c.fill_poly(outer, INK)
    inner = rrect_poly(cx, cy, 86, 118, 5, deg)
    c.fill_poly(inner, (255, 241, 211))
    # red header band
    c.fill_poly([rot_pt(-43, -56, cx, cy, deg), rot_pt(43, -56, cx, cy, deg),
                 rot_pt(43, -33, cx, cy, deg), rot_pt(-43, -33, cx, cy, deg)], (190, 54, 42))
    draw_text(c, "ORDER", 162, 248, 3.6, CREAM, spacing=1.18)
    # order scribbles
    cols = [(92, 50, 36), (124, 61, 42)]
    for i, y in enumerate((-14, 4, 22)):
        x0, x1 = -32, 16 - i * 5
        p0 = rot_pt(x0, y, cx, cy, deg)
        p1 = rot_pt(x0 + 10, y - 3, cx, cy, deg)
        p2 = rot_pt(x1, y + 2, cx, cy, deg)
        c.stroke(catmull([p0, p1, p2], 6), 4.5, cols[i % 2], alpha=0.9)
    # bowl stamp
    sx, sy = rot_pt(20, 42, cx, cy, deg)
    c.ellipse(sx, sy, 17, 17, (194, 57, 43))
    c.fill_poly([(sx - 10, sy - 3), (sx + 10, sy - 3), (sx + 6, sy + 7), (sx - 6, sy + 7)], CREAM)
    c.stroke([(sx - 5, sy - 10), (sx - 3, sy - 15)], 2.5, CREAM)
    c.stroke([(sx + 3, sy - 10), (sx + 5, sy - 15)], 2.5, CREAM)
    # checkbox ticks
    for i, y in enumerate((-14, 4, 22)):
        p = rot_pt(-36, y, cx, cy, deg)
        c.circle(p[0], p[1], 3.6, (80, 34, 28))


def draw_banner(c):
    # pole
    c.stroke([(806, 158), (802, 362)], 15, INK, caps=True)
    c.stroke([(806, 160), (802, 360)], 8, (128, 72, 40), caps=True)
    c.circle(806, 150, 12, INK)
    c.circle(806, 150, 7.5, GOLD)
    c.circle(804, 148, 3.2, GOLD_HI)
    # wavy red banner with cream border
    top, bot = 170, 352
    left = 810
    right = 922
    waves = []
    for k in range(7):
        frac = k / 6.0
        yy = lerp(top, bot, frac)
        waves.append((right + 5 * math.sin(frac * math.pi * 2.2), yy))
    poly = [(left, top)] + waves + [(left, bot)]
    shadow = [(x + 5, y + 6) for x, y in poly]
    c.fill_poly(shadow, (24, 11, 12), alpha=0.42)
    c.fill_poly([(left - 4, top - 4)] + [(x + 4, y - 4) for x, y in waves] + [(left - 4, bot + 4)], INK)
    c.fill_poly(poly, (186, 48, 38))
    inner_r = []
    for k in range(6):
        frac = (k + 1) / 7.0
        yy = lerp(top, bot, frac)
        inner_r.append((right - 7 + 4 * math.sin(frac * math.pi * 2.2), yy))
    inner_poly = [(left + 6, top + 8)] + inner_r + [(left + 6, bot - 8)]
    c.fill_poly(inner_poly, (206, 62, 46), alpha=0.65)
    # border line
    border = [(left + 4, top + 5)] + [(x - 4, y) for x, y in waves[1:-1]] + [(left + 4, bot - 5)]
    c.stroke(border, 4.0, (255, 224, 173), alpha=0.85, caps=False)
    # vertical RAMEN
    draw_text(c, "RAMEN", 856, 177, 3.8, CREAM, spacing=1.12, vertical=True)
    # bottom fringe
    for i in range(6):
        x0 = left + 8 + i * 16
        c.fill_poly([(x0, bot - 2), (x0 + 12, bot - 2), (x0 + 6, bot + 15)], (255, 220, 160), alpha=0.92)


def draw_pot(c, cx, rim_y, rx, ry, body_color, hi_color, broth_color):
    # body
    body = [(cx - rx, rim_y - 2), (cx - rx + 8, rim_y + 56), (cx - rx + 30, rim_y + 93),
            (cx - rx + 58, rim_y + 101), (cx + rx - 58, rim_y + 101), (cx + rx - 30, rim_y + 93),
            (cx + rx - 8, rim_y + 56), (cx + rx, rim_y - 2)]
    c.fill_poly(body, INK)
    inner = [(cx - rx + 9, rim_y + 2), (cx - rx + 16, rim_y + 54), (cx - rx + 36, rim_y + 85),
             (cx - rx + 60, rim_y + 92), (cx + rx - 60, rim_y + 92), (cx + rx - 36, rim_y + 85),
             (cx + rx - 16, rim_y + 54), (cx + rx - 9, rim_y + 2)]
    c.fill_poly(inner, body_color)
    # body highlight and shade
    c.fill_poly([(cx - rx + 16, rim_y + 16), (cx - rx + 25, rim_y + 72), (cx - rx + 45, rim_y + 86),
                 (cx - rx + 58, rim_y + 86), (cx - rx + 37, rim_y + 50), (cx - rx + 40, rim_y + 14)],
                hi_color, alpha=0.72)
    c.fill_poly([(cx + rx - 52, rim_y + 18), (cx + rx - 36, rim_y + 70), (cx + rx - 56, rim_y + 86),
                 (cx + rx - 63, rim_y + 86), (cx + rx - 46, rim_y + 50)], (22, 12, 16), alpha=0.28)
    # side handles
    for s in (-1, 1):
        hx = cx + s * (rx + 5)
        c.stroke(catmull([(hx - s * 2, rim_y + 18), (hx + s * 19, rim_y + 22),
                          (hx + s * 21, rim_y + 48), (hx + s * 3, rim_y + 58)], 8), 11, INK)
        c.stroke(catmull([(hx - s * 2, rim_y + 18), (hx + s * 17, rim_y + 23),
                          (hx + s * 18, rim_y + 46), (hx + s * 4, rim_y + 55)], 8), 6, body_color)
    # rim: outer, inner wall, broth
    c.ellipse(cx, rim_y, rx + 6, ry + 8, INK)
    c.ellipse(cx, rim_y, rx, ry, (176, 86, 42))
    c.ellipse(cx - 2, rim_y - 2, rx - 9, ry - 6, (226, 128, 62))
    c.ellipse(cx, rim_y + 1, rx - 15, ry - 7, (46, 23, 18))
    c.ellipse(cx, rim_y + 4, rx - 22, ry - 10, broth_color)
    c.ellipse(cx - rx * 0.23, rim_y + 3, rx * 0.36, ry * 0.38, GOLD_HI, alpha=0.6)
    # surface bubbles / oil
    for bx, by, br in ((-34, 0, 7), (-12, 9, 5), (16, 3, 8), (38, 10, 5), (5, -4, 4)):
        c.ellipse(cx + bx, rim_y + 6 + by, br, br * 0.55, (255, 228, 158), alpha=0.78)
    # rim front highlight
    c.stroke(catmull([(cx - rx + 8, rim_y + 8), (cx, rim_y + ry + 2), (cx + rx - 8, rim_y + 8)], 10),
             5.0, (255, 190, 110), alpha=0.85)


def draw_steam_post(out):
    """Soft translucent steam wisps + lantern bloom, rendered as a soft overlay."""
    wisps = [
        # left stock pot
        ([(138, 606), (112, 552), (154, 500), (122, 438), (146, 378), (118, 324)], 25, 0.46),
        ([(176, 604), (198, 552), (170, 498), (196, 442), (178, 392)], 19, 0.38),
        # right boiling pot
        ([(852, 642), (884, 592), (844, 540), (876, 482), (850, 430)], 23, 0.42),
        ([(902, 638), (926, 588), (898, 538), (920, 490)], 16, 0.34),
        # delivery bowl in the right arm
        ([(818, 356), (798, 320), (826, 286), (810, 258)], 15, 0.38),
        ([(846, 354), (866, 322), (846, 294)], 11, 0.28),
        # big foreground bowl
        ([(408, 786), (378, 726), (412, 676), (386, 616), (412, 566)], 28, 0.46),
        ([(512, 776), (538, 716), (500, 662), (534, 606), (512, 548)], 30, 0.44),
        ([(602, 786), (636, 730), (602, 678), (632, 628), (612, 572)], 25, 0.40),
    ]
    # Steam is very low-frequency, so evaluate the distance field at 512x512
    # and blend the 2x2 blocks back at full resolution.  Much faster than
    # scanning every 1024-space pixel against every curve segment.
    HW = W // 2
    HH = H // 2
    ov = [0.0] * (HW * HH)
    for ctrl, width, strength in wisps:
        pts = catmull(ctrl, 5)
        hpts = [(p[0] * 0.5, p[1] * 0.5) for p in pts]
        n = len(hpts)
        segs = []
        for i in range(n - 1):
            x0, y0 = hpts[i]
            x1, y1 = hpts[i + 1]
            dx, dy = x1 - x0, y1 - y0
            l2 = dx * dx + dy * dy
            if l2 < 1e-6:
                continue
            segs.append((x0, y0, dx, dy, l2, i))
        if not segs:
            continue
        rad = width * 0.72
        r2lim = rad * rad
        pad = rad + 2.0
        xmin = max(0, int(min(p[0] for p in hpts) - pad))
        xmax = min(HW - 1, int(max(p[0] for p in hpts) + pad))
        ymin = max(0, int(min(p[1] for p in hpts) - pad))
        ymax = min(HH - 1, int(max(p[1] for p in hpts) + pad))
        invr2 = 1.0 / r2lim
        nseg = float(n - 1)
        sin = math.sin
        pi = math.pi
        for y in range(ymin, ymax + 1):
            row = y * HW
            for x in range(xmin, xmax + 1):
                best = 1e18
                best_t = 0.0
                for x0, y0, dx, dy, l2, si in segs:
                    px = x - x0
                    py = y - y0
                    t = (px * dx + py * dy) / l2
                    if t < 0.0:
                        t = 0.0
                    elif t > 1.0:
                        t = 1.0
                    qx = px - dx * t
                    qy = py - dy * t
                    d2 = qx * qx + qy * qy
                    if d2 < best:
                        best = d2
                        best_t = (si + t) / nseg
                if best >= r2lim:
                    continue
                q = 1.0 - best * invr2
                fade = sin(pi * (0.04 + 0.92 * best_t)) ** 0.65
                ov[row + x] += strength * fade * q * q
    # composite steam overlay (2x2 blocks)
    buf = out
    for yy in range(HH):
        y0 = yy * 2
        y1 = y0 + 1
        row0 = y0 * W * 3
        row1 = y1 * W * 3
        base = yy * HW
        for xx in range(HW):
            a = ov[base + xx]
            if a < 0.012:
                continue
            if a > 0.82:
                a = 0.82
            ia = 1.0 - a
            pr = 255 * a
            pg = 246 * a
            pb = 224 * a
            for off, row in ((xx * 6, row0), (xx * 6 + 3, row0), (xx * 6, row1), (xx * 6 + 3, row1)):
                idx = row + off
                buf[idx] = int(buf[idx] * ia + pr)
                buf[idx + 1] = int(buf[idx + 1] * ia + pg)
                buf[idx + 2] = int(buf[idx + 2] * ia + pb)

    # warm halo bloom around the two lanterns
    for cx, cy, rad, strength in ((120, 122, 125, 0.30), (902, 100, 125, 0.30)):
        for y in range(max(0, int(cy - rad)), min(H, int(cy + rad) + 1)):
            dy = y - cy
            for x in range(max(0, int(cx - rad)), min(W, int(cx + rad) + 1)):
                dx = x - cx
                d2 = dx * dx + dy * dy
                if d2 >= rad * rad:
                    continue
                q = 1.0 - math.sqrt(d2) / rad
                a = strength * q * q
                idx = (y * W + x) * 3
                buf[idx] = min(255, int(buf[idx] + 90 * a))
                buf[idx + 1] = min(255, int(buf[idx + 1] + 62 * a))
                buf[idx + 2] = min(255, int(buf[idx + 2] + 20 * a))


# ---------------------------------------------------------------------------
# Foreground ramen bowl
# ---------------------------------------------------------------------------
def draw_main_bowl(c):
    cx, cy = 512, 850
    rx, ry = 226, 88
    # ground shadow
    c.ellipse(cx, 983, 215, 31, (20, 9, 10), alpha=0.48)
    # foot ring
    c.fill_poly(rrect_poly(cx, 970, 190, 32, 13), INK)
    c.fill_poly(rrect_poly(cx, 967, 178, 20, 9), (58, 81, 100))
    c.fill_poly(rrect_poly(cx - 20, 962, 112, 8, 4), (117, 148, 166), alpha=0.6)

    # bowl body silhouette
    left = cx - rx
    right = cx + rx
    body = catmull([(left, cy), (left + 28, cy + 60), (cx - 126, cy + 118), (cx - 58, cy + 140)], 10)
    body2 = catmull([(cx + 58, cy + 140), (cx + 126, cy + 118), (right - 28, cy + 60), (right, cy)], 10)
    lower = catmull([(cx - 58, cy + 140), (cx - 30, cy + 148), (cx + 30, cy + 148), (cx + 58, cy + 140)], 10)
    body = body + lower[1:-1] + list(reversed(body2))
    c.fill_poly([(x + 5, y + 5) for x, y in body], INK, alpha=0.45)
    c.fill_poly([(cx + (x - cx) * 1.022, cy + (y - cy) * 1.018) for x, y in body], INK)
    c.fill_poly(body, (34, 56, 75))
    # body shading & highlight
    c.fill_poly(catmull([(left + 20, cy + 24), (left + 42, cy + 86), (cx - 146, cy + 116),
                         (cx - 120, cy + 78), (left + 52, cy + 26)], 8), (64, 99, 121), alpha=0.8)
    c.fill_poly(catmull([(right - 20, cy + 22), (right - 42, cy + 82), (cx + 140, cy + 112),
                         (cx + 112, cy + 72), (right - 48, cy + 22)], 8), (21, 36, 52), alpha=0.65)
    # red decorative band following the bowl curve
    band_top = catmull([(left + 10, cy + 24), (left + 40, cy + 70), (cx - 128, cy + 104), (cx, cy + 113),
                        (cx + 128, cy + 104), (right - 40, cy + 70), (right - 10, cy + 24)], 10)
    band_bot = [(x, y + 23) for x, y in band_top]
    c.fill_poly([(x, y + 2) for x, y in band_top] + [(x, y - 1) for x, y in reversed(band_bot)],
                (188, 52, 41))
    # thin cream pinstripes around the band
    c.stroke([(x, y - 4) for x, y in band_top], 4.0, CREAM, alpha=0.9, caps=False)
    c.stroke([(x, y + 4) for x, y in band_bot], 4.0, CREAM, alpha=0.9, caps=False)
    # tiny repeating cream wave marks on band
    for i in range(1, len(band_top) - 1, 3):
        x, y = band_top[i]
        c.circle(x, y + 12, 3.3, CREAM, alpha=0.9)

    # rim
    c.ellipse(cx, cy, rx, ry, INK)
    c.ellipse(cx, cy, rx - 2, ry - 2, (255, 243, 220))
    c.ellipse(cx, cy + 1, rx - 16, ry - 8, (232, 207, 173))
    c.ellipse(cx, cy + 3, rx - 29, ry - 15, (53, 26, 20))
    c.ellipse(cx, cy + 5, rx - 35, ry - 18, BROTH)

    # broth inner gradient
    c.ellipse(cx, cy + 7, rx - 42, ry - 22, BROTH_HI, alpha=0.88)
    c.ellipse(cx - 32, cy + 1, rx - 88, ry - 38, (247, 182, 76), alpha=0.55)
    c.ellipse(cx + 46, cy + 14, rx - 102, ry - 36, (184, 103, 30), alpha=0.55)
    # oil droplets
    for dx, dy, rr in ((-110, -8, 6), (-68, 18, 8), (30, -22, 5), (96, 14, 7), (142, -8, 5),
                       (-4, 26, 5), (60, 28, 4)):
        c.ellipse(cx + dx, cy + dy, rr, rr * 0.55, (255, 230, 162), alpha=0.65)

    # nori sheets standing at the back right
    for i, (nx, ny, deg) in enumerate(((610, 788, 13), (646, 794, 20))):
        poly = [rot_pt(px, py, nx, ny, deg) for px, py in [(-19, -44), (19, -44), (22, 45), (-18, 45)]]
        c.fill_poly([(x + 4, y + 4) for x, y in poly], INK, alpha=0.45)
        c.fill_poly([(px + (8 if px > nx else -8) * 0.0, py) for px, py in poly], INK)
        inner = [rot_pt(px, py, nx, ny, deg) for px, py in [(-14, -39), (14, -39), (17, 40), (-13, 40)]]
        c.fill_poly(inner, (38, 82, 54))
        c.stroke([rot_pt(-7, -36, nx, ny, deg), rot_pt(-8, 30, nx, ny, deg)], 4, (64, 115, 72), alpha=0.8)
        c.stroke([rot_pt(7, -32, nx, ny, deg), rot_pt(8, 24, nx, ny, deg)], 3, (24, 56, 39), alpha=0.75)

    # chashu pork slices on the left
    for sx, sy, deg in ((406, 852, -14), (440, 836, -4)):
        c.ellipse(sx + 3, sy + 5, 55, 36, (104, 57, 35), rot=deg, alpha=0.7)
        c.ellipse(sx, sy, 54, 35, INK, rot=deg)
        c.ellipse(sx, sy, 48, 29, (174, 92, 55), rot=deg)
        c.ellipse(sx - 6, sy - 4, 34, 19, (204, 120, 76), rot=deg)
        # fat spiral
        sp = []
        for i in range(19):
            th = i / 18.0 * math.pi * 3.2
            rr = 3 + i * 0.9
            sp.append(rot_pt(rr * math.cos(th) * 1.1, rr * math.sin(th) * 0.65, sx, sy, deg))
        c.stroke(sp, 4.2, (242, 205, 168), alpha=0.92)
        c.circle(sx - 3, sy - 3, 3.6, (246, 211, 176))

    # narutomaki fish cake, back left
    nx, ny = 436, 804
    c.ellipse(nx + 3, ny + 4, 35, 27, (104, 57, 35), alpha=0.55)
    c.ellipse(nx, ny, 35, 27, INK)
    c.ellipse(nx, ny, 30, 22, (255, 244, 225))
    sp = []
    for i in range(22):
        th = i / 21.0 * math.pi * 5.0
        rr = 3 + i * 0.95
        sp.append((nx + rr * math.cos(th), ny + rr * math.sin(th) * 0.72))
    c.stroke(sp, 5.0, (232, 105, 112))
    c.circle(nx, ny, 3.5, (232, 105, 112))

    # soft-boiled egg half on the right
    ex, ey, deg = 612, 842, 12
    c.ellipse(ex + 4, ey + 5, 55, 40, (104, 57, 35), rot=deg, alpha=0.55)
    c.ellipse(ex, ey, 56, 41, INK, rot=deg)
    c.ellipse(ex, ey, 50, 35, (255, 248, 232), rot=deg)
    c.ellipse(ex - 4, ey - 1, 33, 23, (250, 226, 190), rot=deg)
    c.ellipse(ex + 1, ey + 3, 28, 22, INK, rot=deg)
    c.ellipse(ex + 1, ey + 3, 25, 19, (247, 159, 32), rot=deg)
    c.ellipse(ex - 7, ey - 4, 13, 8, (255, 200, 84), rot=deg)
    c.ellipse(ex - 11, ey - 7, 5, 3.5, (255, 235, 174), rot=deg)
    c.ellipse(ex + 12, ey + 14, 8, 5, (224, 126, 24), rot=deg, alpha=0.7)

    # noodles: a generous tangled nest in the centre-front, drawn on top so
    # the wavy strands read clearly against the darker golden broth
    noodle_paths = [
        [(462, 846), (488, 828), (516, 848), (550, 830), (584, 850)],
        [(456, 868), (486, 848), (520, 868), (552, 848), (588, 872)],
        [(470, 888), (502, 870), (534, 890), (564, 872), (590, 892)],
        [(492, 844), (512, 860), (538, 844)],
        [(496, 902), (520, 882), (548, 900), (570, 884)],
        [(550, 854), (570, 840), (588, 858)],
    ]
    for ctrl in noodle_paths:
        pts = catmull(ctrl, 10)
        c.stroke([(x + 2, y + 5) for x, y in pts], 15.0, (126, 79, 35), alpha=0.88)
        c.stroke(pts, 12.5, (238, 192, 102))
        c.stroke([(x, y - 2.2) for x, y in pts], 6.0, NOODLE, alpha=0.98)
        c.stroke([(x - 0.5, y - 3.6) for x, y in pts], 2.4, (255, 248, 214), alpha=0.85)

    # scallion rings and corn scattered over the front
    scallions = [(470, 886, 10), (506, 894, 9), (548, 884, 11), (580, 868, 8), (432, 880, 8),
                 (524, 862, 9), (494, 862, 7), (566, 858, 7), (456, 804, 8), (598, 806, 7),
                 (388, 852, 8), (650, 856, 8), (540, 830, 8), (478, 824, 7)]
    for sx, sy, sr in scallions:
        c.ellipse(sx + 1, sy + 2, sr + 2, sr + 1, (104, 57, 35), alpha=0.5)
        c.ellipse(sx, sy, sr, sr * 0.72, (72, 139, 63))
        c.ellipse(sx, sy, sr - 3, sr * 0.72 - 2.5, (154, 207, 107))
        c.ellipse(sx, sy, sr * 0.36, sr * 0.26, (72, 139, 63))
    for kx, ky, deg in ((486, 836, -20), (500, 846, 15), (476, 844, 35), (618, 880, -10)):
        c.ellipse(kx + 1, ky + 2, 12, 8, (126, 74, 36), rot=deg, alpha=0.6)
        c.ellipse(kx, ky, 11, 7.5, (255, 208, 86), rot=deg)
        c.ellipse(kx - 2, ky - 2, 6, 3, (255, 235, 156), rot=deg, alpha=0.8)
    # sesame seeds
    for i in range(16):
        th = i * 2.399
        rr = 40 + (i * 37) % 120
        px = 512 + rr * math.cos(th) * 1.15
        py = 852 + rr * math.sin(th) * 0.42
        if 350 < px < 692 and 790 < py < 905:
            c.ellipse(px, py, 3.2, 1.9, (255, 243, 210), rot=th * 57, alpha=0.9)

    # rim front highlight arc and a little sparkle
    c.stroke(catmull([(cx - 212, cy + 10), (cx - 160, cy + 62), (cx - 66, cy + 86), (cx + 20, cy + 92)], 10),
             7.0, WHITE, alpha=0.85)
    c.stroke(catmull([(cx + 44, cy + 91), (cx + 132, cy + 76), (cx + 190, cy + 42)], 10),
             4.0, (255, 246, 226), alpha=0.65)


def draw_small_bowl(c, cx, cy, rx, ry, with_noodles=False):
    """Small ceramic ramen bowl used for the delivered bowl and mini helper."""
    c.ellipse(cx, cy + ry * 1.95, rx * 1.02, ry * 0.32, INK, alpha=0.38)
    # foot
    c.fill_poly(rrect_poly(cx, cy + ry * 1.92, rx * 0.78, ry * 0.34, ry * 0.12), INK)
    c.fill_poly(rrect_poly(cx, cy + ry * 1.88, rx * 0.68, ry * 0.2, ry * 0.08), (60, 86, 106))
    body = catmull([(cx - rx, cy), (cx - rx + 8, cy + ry * 1.12), (cx - rx * 0.50, cy + ry * 1.78)], 7)
    body += catmull([(cx - rx * 0.50, cy + ry * 1.78), (cx, cy + ry * 1.96), (cx + rx * 0.50, cy + ry * 1.78)], 7)[1:]
    body += list(reversed(catmull([(cx + rx * 0.50, cy + ry * 1.78), (cx + rx - 8, cy + ry * 1.12), (cx + rx, cy)], 7)))
    c.fill_poly([(cx + (x - cx) * 1.06, cy + (y - cy) * 1.05) for x, y in body], INK)
    c.fill_poly(body, (34, 56, 75))
    c.fill_poly([(cx - rx + 9, cy + 6), (cx - rx + 20, cy + ry * 1.05), (cx - rx * 0.42, cy + ry * 1.68),
                 (cx - rx * 0.35, cy + ry * 1.35), (cx - rx + 32, cy + ry * 0.70)], (70, 108, 130), alpha=0.85)
    c.fill_poly([(cx - rx + 6, cy + ry * 0.82), (cx + rx - 6, cy + ry * 0.82), (cx + rx - 12, cy + ry * 1.10),
                 (cx - rx + 12, cy + ry * 1.10)], (188, 52, 41))
    c.fill_poly([(cx - rx + 13, cy + ry * 1.20), (cx + rx - 13, cy + ry * 1.20), (cx + rx - 17, cy + ry * 1.30),
                 (cx - rx + 17, cy + ry * 1.30)], (244, 224, 190), alpha=0.85)
    c.ellipse(cx, cy, rx, ry, INK)
    c.ellipse(cx, cy, rx - 6, ry - 4, CREAM)
    c.ellipse(cx, cy + 2, rx - 17, ry - 9, (53, 26, 20))
    c.ellipse(cx, cy + 4, rx - 22, ry - 11, BROTH)
    c.ellipse(cx - rx * 0.18, cy + 2, rx * 0.5, ry * 0.48, BROTH_HI, alpha=0.8)
    if with_noodles:
        for i, dy in enumerate((-2, 4, 9)):
            pts = [(cx - rx * 0.5 + t * rx, cy + dy + 4 * math.sin(t * 7 + i)) for t in (0, 0.25, 0.5, 0.75, 1.0)]
            c.stroke(catmull(pts, 5), 7.0, (232, 188, 101))
            c.stroke([(x, y - 1.5) for x, y in catmull(pts, 5)], 3.0, NOODLE)
        c.ellipse(cx + rx * 0.28, cy + 2, rx * 0.22, ry * 0.38, INK)
        c.ellipse(cx + rx * 0.28, cy + 2, rx * 0.18, ry * 0.3, (255, 247, 230))
        c.ellipse(cx + rx * 0.28, cy + 3, rx * 0.09, ry * 0.16, (247, 159, 32))
        for k in range(4):
            c.ellipse(cx - rx * 0.25 + k * rx * 0.18, cy + 4 + (k % 2) * 4, 5, 3.5, GREEN)
    c.stroke(catmull([(cx - rx + 12, cy + 4), (cx, cy + ry), (cx + rx - 12, cy + 4)], 8), 4.0, WHITE, alpha=0.8)


def draw_cloth(c):
    cx, cy, deg = 256, 726, -12
    local = [(-49, -25), (45, -30), (53, -6), (47, 21), (34, 31), (17, 25),
             (2, 33), (-15, 25), (-33, 31), (-46, 18), (-53, 0)]
    poly = [rot_pt(px, py, cx, cy, deg) for px, py in local]
    c.fill_poly([(x + 5, y + 6) for x, y in poly], INK, alpha=0.4)
    c.fill_poly([(cx + (x - cx) * 1.1, cy + (y - cy) * 1.13) for x, y in poly], INK)
    c.fill_poly(poly, (255, 244, 218))
    c.fill_poly([rot_pt(px, py, cx, cy, deg) for px, py in [(-46, -2), (50, -4), (47, 11), (-47, 13)]],
                (204, 67, 49), alpha=0.92)
    c.fill_poly([rot_pt(px, py, cx, cy, deg) for px, py in [(-46, 14), (46, 12), (36, 28), (17, 23),
                                                           (2, 31), (-15, 23), (-33, 29), (-45, 17)]],
                (230, 204, 166), alpha=0.8)
    # subtle kitchen-check weave
    for i in range(-3, 4):
        c.stroke([rot_pt(i * 14, -22, cx, cy, deg), rot_pt(i * 14 + 3, 24, cx, cy, deg)], 2.2,
                 (205, 174, 133), alpha=0.5)
        c.stroke([rot_pt(-40, i * 13 - 2, cx, cy, deg), rot_pt(42, i * 13 + 1, cx, cy, deg)], 2.0,
                 (205, 174, 133), alpha=0.35)
    # diagonal drape folds
    c.stroke(catmull([rot_pt(8, -24, cx, cy, deg), rot_pt(16, 0, cx, cy, deg), rot_pt(10, 22, cx, cy, deg)], 6),
             3.4, (164, 126, 92), alpha=0.55)
    c.stroke(catmull([rot_pt(-30, -18, cx, cy, deg), rot_pt(-22, 2, cx, cy, deg), rot_pt(-28, 20, cx, cy, deg)], 6),
             3.0, (164, 126, 92), alpha=0.45)
    c.stroke([rot_pt(-36, -21, cx, cy, deg), rot_pt(-4, -24, cx, cy, deg)], 4.2, WHITE, alpha=0.85)


def draw_thumb_hand(c, cx, cy):
    # chunky coral mitt giving an enthusiastic thumbs-up
    c.ellipse(cx, cy, 41, 39, INK)
    c.fill_poly([(cx - 12, cy - 30), (cx - 12, cy - 72), (cx + 6, cy - 82), (cx + 21, cy - 70),
                 (cx + 19, cy - 28)], INK)
    c.fill_poly(rrect_poly(cx, cy, 67, 62, 22), INK)
    c.fill_poly(rrect_poly(cx + 3, cy - 55, 25, 66, 12), INK)
    c.fill_poly(rrect_poly(cx, cy, 60, 55, 19), OCTO)
    c.fill_poly(rrect_poly(cx + 3, cy - 53, 17, 61, 8), OCTO)
    c.fill_poly(rrect_poly(cx - 7, cy - 35, 8, 32, 4), OCTO_HI, alpha=0.9)
    c.fill_poly(rrect_poly(cx + 14, cy - 54, 6, 25, 3), OCTO_HI, alpha=0.9)
    # curled fingers
    for i in range(3):
        y = cy - 12 + i * 13
        c.stroke(catmull([(cx - 18, y - 2), (cx - 4, y + 2), (cx + 12, y - 1)], 6), 5.0, (155, 57, 38), alpha=0.85)
    c.stroke([(cx - 27, cy - 16), (cx - 30, cy + 2), (cx - 24, cy + 17)], 6, INK)
    c.ellipse(cx - 19, cy - 5, 7, 13, OCTO_HI, alpha=0.65)
    # little motion sparks
    for dx, dy, r1 in ((-54, -56, 13), (44, -66, 11)):
        c.fill_poly(star_poly(cx + dx, cy + dy, r1, r1 * 0.38, n=4, rot=15), GOLD_HI)


def draw_mini_octopus(c):
    # a tiny hopeful helper peeking over the counter with an empty bowl
    hx, hy = 98, 906
    # small held bowl (to the upper right of the tiny octopus)
    bx, by = 168, 862
    c.ellipse(bx + 2, by + 24, 33, 8, INK, alpha=0.35)
    c.fill_poly([(bx - 38, by), (bx + 38, by), (bx + 27, by + 29), (bx - 27, by + 29)], INK)
    c.fill_poly([(bx - 31, by + 2), (bx + 31, by + 2), (bx + 23, by + 24), (bx - 23, by + 24)], (34, 56, 75))
    c.fill_poly([(bx - 27, by + 10), (bx + 27, by + 10), (bx + 24, by + 18), (bx - 24, by + 18)], (190, 54, 42))
    c.ellipse(bx, by, 38, 14, INK)
    c.ellipse(bx, by, 33, 10, CREAM)
    c.ellipse(bx, by + 2, 25, 5, (68, 34, 25))
    # tiny arms holding the bowl and gripping the counter
    for ctrl, w0, w1, hi_side in (
        ([(128, 928), (146, 900), (156, 880), (158, 870)], 22, 9, 1),
        ([(70, 930), (48, 930), (38, 916), (48, 902)], 20, 9, -1),
        ([(110, 944), (94, 960), (76, 956)], 20, 10, -1),
    ):
        arm(c, ctrl, w0, w1, hi_side=hi_side, sucker_side=-hi_side, suckers=False, ow=7.0, seg=10)
    # head
    c.ellipse(hx, hy, 60, 57, INK)
    c.ellipse(hx, hy, 53, 50, (247, 132, 72))
    c.ellipse(hx + 16, hy + 14, 36, 32, OCTO_SH, alpha=0.65)
    c.ellipse(hx - 16, hy - 20, 30, 20, OCTO_HI, rot=-18, alpha=0.9)
    # tiny headband
    c.fill_poly([(hx - 54, hy - 28), (hx + 54, hy - 28), (hx + 48, hy - 8), (hx - 48, hy - 8)], INK)
    c.fill_poly([(hx - 50, hy - 25), (hx + 50, hy - 25), (hx + 46, hy - 11), (hx - 46, hy - 11)], CREAM)
    c.fill_poly([(hx - 48, hy - 20), (hx + 48, hy - 20), (hx + 47, hy - 15), (hx - 47, hy - 15)], (212, 62, 46))
    c.stroke([(hx - 50, hy - 22), (hx - 68, hy - 36)], 9, INK)
    c.stroke([(hx - 50, hy - 22), (hx - 68, hy - 36)], 5, CREAM)
    # big eyes looking up at the big bowl
    for ex in (hx - 21, hx + 21):
        c.ellipse(ex, hy + 5, 18, 21, INK)
        c.ellipse(ex, hy + 5, 14, 17, (255, 250, 236))
        c.ellipse(ex + 4, hy + 2, 9, 12, (68, 30, 23))
        c.ellipse(ex + 6, hy + 1, 6, 8, (20, 10, 12))
        c.ellipse(ex + 2, hy - 4, 3.5, 4.5, WHITE)
    c.ellipse(hx - 36, hy + 26, 12, 7, (236, 92, 68), alpha=0.65)
    c.ellipse(hx + 36, hy + 26, 12, 7, (236, 92, 68), alpha=0.65)
    c.stroke(catmull([(hx - 9, hy + 31), (hx, hy + 37), (hx + 9, hy + 31)], 6), 5.0, INK)
    c.ellipse(hx, hy + 36, 6, 4, (240, 118, 104))


def draw_condiments(c):
    # chopstick cup
    cx, cy = 884, 914
    c.ellipse(cx, 974, 47, 11, (20, 9, 10), alpha=0.45)
    for i, (x0, x1) in enumerate(((866, 842), (880, 860), (894, 884))):
        c.stroke([(x0, 902), (x1, 806)], 9, INK, caps=True)
        c.stroke([(x0, 900), (x1, 808)], 5, (190, 123, 66), caps=True)
        c.stroke([(x1 + 2, 798), (x1 + 3, 812)], 9, INK, caps=True)
        c.stroke([(x1 + 2, 800), (x1 + 3, 811)], 5, (206, 56, 43), caps=True)
    body = [(cx - 38, cy - 46), (cx + 38, cy - 46), (cx + 31, cy + 50), (cx - 31, cy + 50)]
    c.fill_poly([(x + 3, y + 4) for x, y in body], INK, alpha=0.4)
    c.fill_poly([(cx - 44, cy - 55), (cx + 44, cy - 55), (cx + 35, cy + 60), (cx - 35, cy + 60)], INK)
    c.fill_poly(body, (172, 47, 39))
    c.fill_poly([(cx - 31, cy - 42), (cx - 16, cy - 42), (cx - 12, cy + 42), (cx - 24, cy + 42)],
                (224, 86, 60), alpha=0.75)
    c.fill_poly([(cx - 38, cy - 4), (cx + 38, cy - 4), (cx + 37, cy + 12), (cx - 37, cy + 12)], (238, 205, 160))
    c.ellipse(cx, cy - 55, 44, 12, INK)
    c.ellipse(cx, cy - 55, 38, 8, (58, 30, 24))
    # soy sauce bottle
    bx, by = 966, 916
    c.ellipse(bx, 976, 33, 10, (20, 9, 10), alpha=0.4)
    c.fill_poly([(bx - 24, by - 38), (bx + 24, by - 38), (bx + 27, by + 54), (bx - 27, by + 54)], INK)
    c.fill_poly([(bx - 19, by - 34), (bx + 19, by - 34), (bx + 21, by + 50), (bx - 21, by + 50)], (48, 28, 23))
    c.fill_poly([(bx - 22, by + 8), (bx + 22, by + 8), (bx + 21, by + 42), (bx - 21, by + 42)], (235, 211, 169))
    c.fill_poly([(bx - 22, by + 8), (bx + 22, by + 8), (bx + 22, by + 15), (bx - 22, by + 15)], (193, 55, 42))
    c.stroke([(bx - 8, by + 24), (bx + 8, by + 24)], 4, (92, 44, 32))
    c.fill_poly([(bx - 12, by - 58), (bx + 12, by - 58), (bx + 14, by - 34), (bx - 14, by - 34)], INK)
    c.fill_poly([(bx - 8, by - 55), (bx + 8, by - 55), (bx + 10, by - 37), (bx - 10, by - 37)], (124, 45, 34))
    c.fill_poly(rrect_poly(bx, by - 62, 22, 10, 3), (232, 180, 72))


def draw_steam_curl_sparkles(c):
    # tiny floating warmth motes / sparkles around lanterns and steam
    for x, y, r in ((64, 240, 4), (184, 200, 3), (948, 248, 4), (858, 220, 3),
                    (300, 548, 3), (742, 572, 4), (732, 320, 3), (286, 304, 3)):
        c.fill_poly(star_poly(x, y, r * 2.4, r * 0.7, n=4, rot=20), GOLD_HI, alpha=0.7)


# ---------------------------------------------------------------------------
# Full scene
# ---------------------------------------------------------------------------
def draw_scene(c):
    draw_planks(c)
    draw_noren(c)
    draw_lantern(c, 120, 122, 58, 70, 0)
    draw_lantern(c, 902, 100, 58, 70, 1)
    draw_left_shelf(c)
    draw_menu_tag(c)
    draw_counter_details(c)
    draw_steam_curl_sparkles(c)

    # ---- back-layer props (behind the octopus) ----
    draw_banner(c)
    draw_order_ticket(c)

    # pots sit on the back edge of the counter
    draw_pot(c, 150, 618, 104, 28, (174, 88, 44), (238, 147, 78), (224, 150, 54))
    draw_pot(c, 860, 646, 86, 24, (46, 65, 80), (95, 128, 149), (232, 166, 63))

    # ---- eight arms: back set first ----
    # 1) upper-left arm holding up the order ticket
    arm(c, [(422, 392), (350, 420), (286, 392), (250, 356)], 47, 20, hi_side=1, sucker_side=-1)
    # 2) mid-left arm stirring the stock pot with a wooden spoon
    arm(c, [(402, 470), (332, 500), (256, 536), (196, 584)], 52, 22, hi_side=1, sucker_side=-1)
    # 3) upper-right arm holding the RAMEN banner pole
    arm(c, [(640, 356), (712, 338), (760, 300), (797, 274)], 47, 20, hi_side=1, sucker_side=-1)
    # 4) mid-right arm presenting a steaming bowl
    arm(c, [(646, 430), (712, 462), (770, 462), (812, 440)], 50, 22, hi_side=1, sucker_side=-1)
    # 5) lower-right arm wielding long chopsticks over the noodle pot
    arm(c, [(640, 480), (706, 516), (760, 548), (800, 588)], 49, 20, hi_side=1, sucker_side=-1)

    # wooden spoon handle into the left pot (drawn over the arm tip)
    c.stroke([(206, 566), (168, 600), (132, 642)], 14, INK, caps=True)
    c.stroke([(204, 564), (166, 598), (131, 640)], 8, (170, 106, 58), caps=True)
    c.ellipse(124, 648, 25, 17, (48, 22, 16), rot=-40)
    c.ellipse(124, 648, 20, 12, (205, 137, 78), rot=-40)
    # hand tip curl over spoon
    c.ellipse(196, 588, 24, 21, INK, rot=-28)
    c.ellipse(196, 588, 18, 15, OCTO, rot=-28)
    c.ellipse(192, 584, 8, 5, OCTO_HI, rot=-28, alpha=0.8)

    # lifted noodle bundle over the right pot (back strands first)
    for i in range(8):
        dx = -27 + i * 7.6
        wob = 2.0 * math.sin(i * 1.9)
        ctrl = [(883 + dx * 0.22, 602), (883 + dx * 0.70 + wob, 592 + (i % 4) * 2.0),
                (883 + dx * 1.02, 616), (886 + dx * 0.92, 648 + (i % 3) * 2.0)]
        pts = catmull(ctrl, 8)
        c.stroke([(x + 1.5, y + 2.5) for x, y in pts], 8.5, (141, 91, 38), alpha=0.85)
        c.stroke(pts, 7.2, (240, 207, 124))
        c.stroke([(x - 1, y - 1.2) for x, y in pts], 3.2, (255, 238, 176), alpha=0.92)
    # long chopsticks crossing in front of the hanging noodles, tips gripping them
    for off, tipx, tipy in ((-5, 886, 612), (6, 894, 628)):
        c.stroke([(796, 580 + off), (838, 592 + off), (tipx, tipy)], 10.0, INK, caps=True)
        c.stroke([(797, 580 + off), (839, 592 + off), (tipx - 1, tipy - 1)], 5.6, (146, 58, 40), caps=True)
        c.stroke([(820, 586 + off), (858, 598 + off)], 2.2, (214, 111, 66), alpha=0.8)
    # a few strands looping over the chopstick tips so they clearly hold the noodles
    for i in range(3):
        x = 878 + i * 5
        pts = catmull([(x, 608), (x + 5, 596 + i), (x + 13, 600 + i * 2), (x + 14, 620 + i)], 8)
        c.stroke([(px + 1.5, py + 2.5) for px, py in pts], 8.0, (141, 91, 38), alpha=0.8)
        c.stroke(pts, 6.6, (245, 214, 133))
        c.stroke([(px, py - 1.2) for px, py in pts], 2.8, (255, 240, 184), alpha=0.9)
    # hand gripping the chopsticks
    c.ellipse(794, 588, 25, 22, INK, rot=24)
    c.ellipse(794, 588, 19, 16, OCTO, rot=24)
    c.ellipse(790, 584, 8, 5, OCTO_HI, rot=24, alpha=0.8)
    c.stroke([(786, 600), (799, 605)], 4.0, (155, 57, 38), alpha=0.8)

    # delivered bowl resting on the mid-right hand
    draw_small_bowl(c, 826, 388, 76, 25, with_noodles=True)
    # supporting tentacle tip in front of the bowl base
    c.ellipse(806, 444, 21, 17, INK, rot=-22)
    c.ellipse(806, 444, 15, 12, OCTO, rot=-22)

    # ---- octopus body ----
    draw_octopus_head(c)

    # ---- foreground bowl & props ----
    draw_main_bowl(c)
    draw_condiments(c)
    draw_mini_octopus(c)

    # ---- front arms (over the body edge, counter and foreground bowl) ----
    # 6) lower-left arm wiping the counter with a cloth
    arm(c, [(444, 540), (398, 610), (340, 676), (294, 704)], 49, 22, hi_side=1, sucker_side=-1)
    # cloth gets pressed under the hand
    draw_cloth(c)
    c.ellipse(287, 700, 26, 21, INK, rot=-20)
    c.ellipse(287, 700, 20, 15, OCTO, rot=-20)
    c.ellipse(283, 696, 8, 5, OCTO_HI, rot=-20, alpha=0.8)

    # 8) lower-right arm giving a cheerful thumbs-up
    arm(c, [(604, 548), (700, 640), (790, 726), (862, 762)], 52, 24, hi_side=1, sucker_side=-1)
    draw_thumb_hand(c, 900, 772)

    # 7) front-left arm sprinkling scallions over the big bowl
    arm(c, [(436, 556), (426, 620), (404, 678), (390, 710)], 44, 20, hi_side=1, sucker_side=-1)
    c.ellipse(390, 714, 24, 21, INK, rot=10)
    c.ellipse(390, 714, 18, 15, OCTO, rot=10)
    c.ellipse(386, 710, 8, 5, OCTO_HI, rot=10, alpha=0.8)
    # falling scallion bits
    for fx, fy, rr, deg in ((382, 740, 8, 30), (398, 752, 7, -25), (412, 768, 8, 50),
                            (372, 768, 6, 15), (432, 760, 7, -40), (404, 730, 6, 70)):
        c.ellipse(fx + 1, fy + 2, rr, rr * 0.55, (88, 58, 33), rot=deg, alpha=0.45)
        c.ellipse(fx, fy, rr, rr * 0.55, (124, 190, 92), rot=deg)
        c.ellipse(fx, fy, rr * 0.4, rr * 0.22, (182, 222, 130), rot=deg)
    # small triumphant sparkles near the thumbs-up
    c.fill_poly(star_poly(956, 704, 12, 4, n=4, rot=20), GOLD_HI, alpha=0.9)


def downsample(buf):
    out = bytearray(W * H * 3)
    stride = BW * 3
    o = 0
    for y in range(H):
        r0 = buf[(2 * y) * stride:(2 * y + 1) * stride]
        r1 = buf[(2 * y + 1) * stride:(2 * y + 2) * stride]
        for x in range(W):
            i = x * 6
            a = r0[i] + r0[i + 3] + r1[i] + r1[i + 3] + 2
            b = r0[i + 1] + r0[i + 4] + r1[i + 1] + r1[i + 4] + 2
            g = r0[i + 2] + r0[i + 5] + r1[i + 2] + r1[i + 5] + 2
            out[o] = a >> 2
            out[o + 1] = b >> 2
            out[o + 2] = g >> 2
            o += 3
    return out


# ---------------------------------------------------------------------------
# PNG writer
# ---------------------------------------------------------------------------
def write_png(path, rgb):
    stride = W * 3
    raw = bytearray()
    prev = None
    for y in range(H):
        row = rgb[y * stride:(y + 1) * stride]
        if prev is None:
            raw.append(0)
            raw.extend(row)
        else:
            raw.append(2)  # Up filter: excellent for smooth gradients
            raw.extend(bytes((a - b) & 255 for a, b in zip(row, prev)))
        prev = row

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n" +
           chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)) +
           chunk(b"IDAT", zlib.compress(bytes(raw), 6)) +
           chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    bg = make_background()
    c = upscale_to_canvas(bg)
    draw_scene(c)
    out = downsample(c.buf)
    draw_steam_post(out)
    write_png(os.path.join(OUT_DIR, "entry.png"), out)


if __name__ == "__main__":
    main()
