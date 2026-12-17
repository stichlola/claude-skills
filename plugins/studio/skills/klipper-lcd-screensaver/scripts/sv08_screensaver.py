# SV08 screensaver for the 128x64 uc1701 display (Klipper extras module)
#
# Idle:     big clock HH:MM; by day a shining sun with drifting clouds,
#           by night a moon, twinkling stars and shooting stars.
# Printing: bitmap view of the SV08 printing the real part (slicer
#           thumbnail) that grows layer by layer, toolhead at the real X.
#
# How it works: replaces display.show_data_group with this object, so the
# stock menu (encoder/click) keeps priority and is untouched.  Draws pixels
# straight into lcd_chip.vram (8 pages x 128 columns, bit0 = top row).
#
# Master copy: ~/printer_data/config/options/lcd/sv08_screensaver.py
# Symlinked into ~/klipper/klippy/extras/ (excluded via .git/info/exclude).
# Offline preview:  python3 sv08_screensaver.py --preview OUTDIR [--thumb X.png]
#
# This file may be distributed under the terms of the GNU GPLv3 license.
import math, os, time, logging, glob

W, H = 128, 64
GIORNI = ['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom']
MESI = ['Gen', 'Feb', 'Mar', 'Apr', 'Mag', 'Giu', 'Lug', 'Ago', 'Set',
        'Ott', 'Nov', 'Dic']
DEG = '\xf8'
BAYER = [[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]


def hsh(n):
    n = (n * 2654435761 + 0x9e3779b9) & 0xffffffff
    n ^= n >> 15
    n = (n * 2246822519) & 0xffffffff
    n ^= n >> 13
    return n


######################################################################
# Font (stock Klipper VGA 8x14, row major, MSB left)
######################################################################

def load_font():
    try:
        from .display import font8x14
    except Exception:
        import sys
        for d in [os.path.expanduser('~/klipper/klippy/extras/display'),
                  os.path.join(os.path.dirname(os.path.realpath(__file__)),
                               'display')]:
            if os.path.isdir(d) and d not in sys.path:
                sys.path.insert(0, d)
        import font8x14
    font = []
    for data in font8x14.VGA_FONT:
        cols = [0] * 8
        for r, b in enumerate(bytearray(data)):
            for i in range(8):
                if (b >> (7 - i)) & 1:
                    cols[i] |= 1 << r
        font.append(cols)
    return font


######################################################################
# Canvas: 128 columns, each an int with bit y = pixel (x, y)
######################################################################

class Canvas:
    def __init__(self, font=None):
        self.cols = [0] * W
        self.font = font

    def clear(self):
        self.cols = [0] * W

    def px(self, x, y, on=True):
        if 0 <= x < W and 0 <= y < H:
            if on:
                self.cols[x] |= 1 << y
            else:
                self.cols[x] &= ~(1 << y)

    def get(self, x, y):
        if 0 <= x < W and 0 <= y < H:
            return (self.cols[x] >> y) & 1
        return 0

    def vline(self, x, y0, y1, on=True):
        if not 0 <= x < W:
            return
        y0 = max(y0, 0)
        y1 = min(y1, H - 1)
        if y1 < y0:
            return
        m = ((1 << (y1 - y0 + 1)) - 1) << y0
        if on:
            self.cols[x] |= m
        else:
            self.cols[x] &= ~m

    def hline(self, x0, x1, y, on=True):
        if not 0 <= y < H:
            return
        cols = self.cols
        b = 1 << y
        if on:
            for x in range(max(x0, 0), min(x1, W - 1) + 1):
                cols[x] |= b
        else:
            b = ~b
            for x in range(max(x0, 0), min(x1, W - 1) + 1):
                cols[x] &= b

    def fill(self, x0, y0, x1, y1, on=True):
        y0 = max(y0, 0)
        y1 = min(y1, H - 1)
        if y1 < y0:
            return
        m = ((1 << (y1 - y0 + 1)) - 1) << y0
        cols = self.cols
        if on:
            for x in range(max(x0, 0), min(x1, W - 1) + 1):
                cols[x] |= m
        else:
            m = ~m
            for x in range(max(x0, 0), min(x1, W - 1) + 1):
                cols[x] &= m

    def rect(self, x0, y0, x1, y1):
        self.hline(x0, x1, y0)
        self.hline(x0, x1, y1)
        self.vline(x0, y0, y1)
        self.vline(x1, y0, y1)

    def or_col(self, x, bits, y):
        if 0 <= x < W and bits:
            bits = bits << y if y >= 0 else bits >> -y
            self.cols[x] |= bits & 0xffffffffffffffff

    def andnot_col(self, x, bits, y):
        if 0 <= x < W and bits:
            bits = bits << y if y >= 0 else bits >> -y
            self.cols[x] &= ~bits

    def sprite(self, x, y, rows):
        # '#' = set pixel, 'o' = clear pixel, other = transparent
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch == '#':
                    self.px(x + i, y + j)
                elif ch == 'o':
                    self.px(x + i, y + j, False)

    def disc(self, cx, cy, r, on=True):
        for dy in range(-r, r + 1):
            dx = int(math.sqrt(r * r - dy * dy + r * 0.8))
            self.hline(cx - dx, cx + dx, cy + dy, on)

    def text(self, x, y, s, clear_bg=True):
        # VGA glyph rows 2..13 are used; y is the cell top
        if self.font is None:
            return
        if isinstance(s, str):
            s = s.encode('latin-1', 'replace')
        for c in bytearray(s):
            gl = self.font[c]
            for i in range(8):
                if clear_bg:
                    self.andnot_col(x + i, 0x3ffc, y)
                self.or_col(x + i, gl[i], y)
            x += 8
        return x

    def text_w(self, s):
        return 8 * len(s)

    def to_pages(self, vram, x_offset=0):
        cols = self.cols
        for p in range(8):
            sh = 8 * p
            vram[p][x_offset:x_offset + W] = bytes(
                [(c >> sh) & 0xff for c in cols])

    def to_pbm(self):
        out = bytearray(b'P4\n%d %d\n' % (W, H))
        for y in range(H):
            for bx in range(W // 8):
                b = 0
                for i in range(8):
                    if (self.cols[bx * 8 + i] >> y) & 1:
                        b |= 0x80 >> i
                out.append(b)
        return bytes(out)


######################################################################
# 7-segment digits with bevelled segments
######################################################################

SEGS = {'0': 'abcdef', '1': 'bc', '2': 'abged', '3': 'abgcd', '4': 'fgbc',
        '5': 'afgcd', '6': 'afgedc', '7': 'abc', '8': 'abcdefg',
        '9': 'abcdfg', '-': 'g', ' ': ''}


_DIGIT_CACHE = {}


def seg_digit(c, x, y, w, h, t, ch):
    key = (w, h, t, ch)
    cols = _DIGIT_CACHE.get(key)
    if cols is None:
        tmp = Canvas()
        _seg_draw(tmp, 0, 0, w, h, t, ch)
        cols = _DIGIT_CACHE[key] = tmp.cols[:w]
    for i in range(w):
        c.or_col(x + i, cols[i], y)


def _seg_draw(c, x, y, w, h, t, ch):
    segs = SEGS.get(ch, '')
    mid = y + (h - t) // 2

    def hseg(yy):
        for k in range(t):
            d = abs(2 * k - (t - 1)) // 2
            c.hline(x + 1 + d, x + w - 2 - d, yy + k)

    def vseg(xx, y0, y1):
        for k in range(t):
            d = abs(2 * k - (t - 1)) // 2
            c.vline(xx + k, y0 + 1 + d, y1 - 1 - d)
    if 'a' in segs:
        hseg(y)
    if 'g' in segs:
        hseg(mid)
    if 'd' in segs:
        hseg(y + h - t)
    if 'f' in segs:
        vseg(x, y, mid + t - 1)
    if 'b' in segs:
        vseg(x + w - t, y, mid + t - 1)
    if 'e' in segs:
        vseg(x, mid, y + h - 1)
    if 'c' in segs:
        vseg(x + w - t, mid, y + h - 1)


######################################################################
# Sky effects
######################################################################

CLOUD_BIG = [
    "......####.......",
    "....##oooo##.....",
    "...#oooooooo#....",
    ".###oooooooo####.",
    "#oooooooooooooo##",
    "#ooooooooooooooo#",
    ".################",
]
CLOUD_SMALL = [
    "...###.....",
    ".##ooo##...",
    "#ooooooo##.",
    "#ooooooooo#",
    ".#########.",
]
BIRD = [["#...#", ".#.#.", "..#.."], [".....", "#####", "..#.."],
        ["..#..", ".#.#.", "#...#"]]


def draw_sun(c, cx, cy, t):
    phase = int(t * 2) & 1
    r = 4
    c.disc(cx, cy, r)
    # sparkle inside the sun
    c.px(cx - 1, cy - 2, False)
    c.px(cx - 2, cy - 1, False)
    for k in range(8):
        a = k * math.pi / 4 + (math.pi / 8 if phase else 0)
        long_ray = (k & 1) == phase
        r0 = r + 2
        r1 = r + (5 if long_ray else 3)
        for rr in range(r0, r1 + 1):
            c.px(int(round(cx + rr * math.cos(a))),
                 int(round(cy + rr * math.sin(a))))


def draw_day_sky(c, t):
    draw_sun(c, 117, 7, t)
    span = W + 20
    x1 = int((t * 1.6) % span) - 18
    c.sprite(x1, 1, CLOUD_BIG)
    x2 = int((t * 1.0 + 70) % span) - 12
    c.sprite(x2, 6, CLOUD_SMALL)
    # an occasional little bird crossing the sky
    period = 37
    n = int(t // period)
    tt = t - n * period
    if tt < 18:
        bx = int(W - tt * 8)
        by = 3 + (hsh(n) % 6) + int(round(math.sin(tt * 1.3)))
        c.sprite(bx, by, BIRD[int(t * 2) % 3])


STARS = [(24, 3), (34, 10), (47, 2), (58, 7), (69, 1), (79, 9), (90, 4),
         (100, 11), (106, 2), (3, 24), (123, 21), (7, 37), (121, 38),
         (40, 13), (64, 12)]


def draw_moon(c, cx, cy):
    c.disc(cx, cy, 6)
    c.disc(cx + 4, cy - 2, 5, False)
    # craters on the lit side
    c.px(cx - 3, cy + 2, False)
    c.px(cx - 1, cy + 4, False)


def draw_night_sky(c, t):
    draw_moon(c, 9, 7)
    f = int(t * 2)
    for i, (x, y) in enumerate(STARS):
        s = (f + hsh(i) % 9) % 9
        if s == 0:
            # bright twinkle: small cross
            c.px(x, y)
            c.px(x - 1, y)
            c.px(x + 1, y)
            c.px(x, y - 1)
            c.px(x, y + 1)
        elif s == 5 and i % 3 == 0:
            pass  # momentarily dim
        else:
            c.px(x, y)
    # shooting star: one every ~11 s, 3 s long
    period = 11.
    n = int(t // period)
    r = hsh(n + 1000)
    start = n * period + (r % 50) / 10.
    dur = 3.
    p = (t - start) / dur
    if 0 <= p < 1:
        direction = 1 if r & 0x100 else -1
        x0 = 22 + (r >> 9) % 40 if direction > 0 else 105 - (r >> 9) % 40
        y0 = (r >> 16) % 3
        dx, dy = 76 * direction, 16
        hx = x0 + p * dx
        hy = y0 + p * dy
        ln = math.hypot(dx, dy)
        ux, uy = dx / ln, dy / ln
        for k in range(0, 14):
            if k > 6 and k % 2:
                continue  # fading dotted tail
            px = int(round(hx - ux * k))
            py = int(round(hy - uy * k))
            if py <= 14:
                c.px(px, py)
        # head glint
        hx, hy = int(round(hx)), int(round(hy))
        if hy <= 14:
            c.px(hx + direction, hy)
            c.px(hx, hy + 1)


######################################################################
# Scenes
######################################################################

def center_text(c, y, s):
    c.text((W - c.text_w(s)) // 2, y, s)


def marquee(s, width, t):
    if len(s) <= width:
        return s
    s2 = s + '   '
    off = int(t * 3) % len(s2)
    return (s2 + s2)[off:off + width]


def draw_clock(c, st, t, night):
    if night:
        draw_night_sky(c, t)
    else:
        draw_day_sky(c, t)
    now = st['now']
    hh = '%02d' % now[3]
    mm = '%02d' % now[4]
    dw, dh, th, gap, colw = 20, 29, 4, 3, 10
    total = 4 * dw + 2 * gap + colw + 2
    x = (W - total) // 2
    y = 16
    seg_digit(c, x, y, dw, dh, th, hh[0])
    seg_digit(c, x + dw + gap, y, dw, dh, th, hh[1])
    cx = x + 2 * dw + gap + 1
    if now[5] % 2 == 0:
        c.fill(cx + 3, y + 7, cx + 6, y + 10)
        c.fill(cx + 3, y + dh - 11, cx + 6, y + dh - 8)
    x2 = cx + colw
    seg_digit(c, x2, y, dw, dh, th, mm[0])
    seg_digit(c, x2 + dw + gap, y, dw, dh, th, mm[1])
    # seconds: a thin dotted track filled as the minute passes
    sx0, sx1 = x, x2 + 2 * dw + gap - 1
    fillx = sx0 + (sx1 - sx0) * now[5] // 59
    for xx in range(sx0, sx1 + 1):
        if xx <= fillx or xx % 3 == 0:
            c.px(xx, y + dh + 2)
    # bottom line: date / temperatures / M117 message
    msg = st.get('message')
    if msg:
        line = marquee(msg, 16, t)
    elif int(t // 4) % 3 == 2 and st.get('ext') is not None:
        line = 'E%3d%s  B%3d%s' % (st['ext'], DEG, st['bed'], DEG)
    else:
        line = '%s %d %s' % (GIORNI[now[6]], now[2], MESI[now[1] - 1])
    center_text(c, 48, line)


# --- print scene geometry ---
BED_Y = 56
AREA_X0, AREA_X1 = 9, 60      # part drawing area
AREA_H = 34
HEAD = [
    "o#######o",
    "#ooooooo#",
    "#o##o##o#",
    "#o#ooo#o#",
    "#o##o##o#",
    "#ooooooo#",
    "o#######o",
    "ooo###ooo",
    "oooo#oooo",
]


class Part:
    """1-bit part image as columns of bits (bit 0 = top row)."""
    def __init__(self, w, h, solid, outline):
        self.w, self.h = w, h
        self.solid = solid      # list of column ints: shaded part
        self.outline = outline  # list of column ints: silhouette edge


def make_part_from_mask(mask, shade):
    # mask[y][x] bool, shade[y][x] 0..16 (higher = darker)
    h = len(mask)
    w = len(mask[0]) if h else 0
    solid = [0] * w
    outline = [0] * w
    for x in range(w):
        for y in range(h):
            if not mask[y][x]:
                continue
            edge = (x == 0 or y == 0 or x == w - 1 or y == h - 1
                    or not mask[y][x - 1] or not mask[y][x + 1]
                    or not mask[y - 1][x] or not mask[y + 1][x])
            if edge:
                outline[x] |= 1 << y
                solid[x] |= 1 << y
            elif shade[y][x] > BAYER[y & 3][x & 3]:
                solid[x] |= 1 << y
    return Part(w, h, solid, outline)


def default_part():
    # stylised vase with cylindrical shading and visible layer lines
    w, h = 34, 32
    mask = [[False] * w for _ in range(h)]
    shade = [[0] * w for _ in range(h)]
    for y in range(h):
        f = y / float(h - 1)          # 0 top .. 1 bottom
        half = 9 + 6 * math.sin(f * math.pi * 1.1 + 0.4) + 2 * f
        if y < 3:
            half = 11                  # lip
        half = min(int(half), w // 2 - 1)
        for x in range(w):
            dx = abs(x - w / 2. + 0.5)
            if dx <= half:
                mask[y][x] = True
                e = dx / max(half, 1)
                s = int(3 + 11 * e * e)
                if y % 4 == 3:
                    s += 3
                shade[y][x] = s
    return make_part_from_mask(mask, shade)


def part_from_image(path, maxw, maxh):
    from PIL import Image
    im = Image.open(path)
    im.load()
    im = im.convert('RGBA')
    bbox = im.getchannel('A').point(lambda a: 255 if a > 96 else 0).getbbox()
    if bbox is None or (bbox[2] - bbox[0] == im.width and
                        bbox[3] - bbox[1] == im.height):
        # no transparency: key out the background colour of the corner
        bg = im.getpixel((0, 0))[:3]
        rgb = im.convert('RGB')
        diff = Image.new('L', im.size)
        diff.putdata([0 if sum(abs(a - b) for a, b in zip(p, bg)) < 40
                      else 255 for p in rgb.getdata()])
        im.putalpha(diff)
        bbox = diff.getbbox()
        if bbox is None:
            return None
    im = im.crop(bbox)
    sc = min(maxw / float(im.width), maxh / float(im.height))
    nw = max(4, int(im.width * sc))
    nh = max(4, int(im.height * sc))
    im = im.resize((nw, nh), Image.LANCZOS)
    alpha = im.getchannel('A').load()
    lum = im.convert('L').load()
    vals = [lum[x, y] for y in range(nh) for x in range(nw)
            if alpha[x, y] > 110]
    if not vals:
        return None
    lo, hi = min(vals), max(vals)
    rng = max(hi - lo, 1)
    mask = [[alpha[x, y] > 110 for x in range(nw)] for y in range(nh)]
    shade = [[int(2 + 12 * (1. - (lum[x, y] - lo) / float(rng)))
              for x in range(nw)] for y in range(nh)]
    return make_part_from_mask(mask, shade)


def draw_printer(c, st, t, part):
    done = st['scene'] == 'done'
    paused = st.get('paused')
    built = 1. if done else max(0., min(1., st.get('built', 0.)))
    # frame: uprights, top beam with bolts, base
    c.fill(0, 0, 1, 63)
    c.fill(67, 0, 68, 63)
    c.fill(0, 0, 68, 2)
    for bx in (4, 64):
        c.px(bx, 1, False)
    c.fill(0, 60, 68, 63)
    for vx in range(6, 64, 4):
        c.vline(vx, 61, 62, False)          # vents in the base
    # bed and its supports
    c.fill(AREA_X0 - 4, BED_Y, AREA_X1 + 4, BED_Y + 1)
    c.vline(14, BED_Y + 2, 59)
    c.vline(55, BED_Y + 2, 59)
    # part, bottom up
    ph = part.h
    py0 = BED_Y - ph                          # top row of the part
    px0 = (AREA_X0 + AREA_X1 + 1 - part.w) // 2
    cut_rows = int(round(ph * built))         # rows already printed
    cut_y = ph - cut_rows                     # part row where print starts
    below = ((1 << ph) - 1) & ~((1 << cut_y) - 1)
    above = (1 << cut_y) - 1
    for i in range(part.w):
        x = px0 + i
        c.or_col(x, part.solid[i] & below, py0)
        if not done:
            # not yet printed: dotted silhouette that shimmers
            dots = (0x5555555555555555 if (i + int(t * 2)) & 1
                    else 0xaaaaaaaaaaaaaaaa)
            c.or_col(x, part.outline[i] & above & dots, py0)
    # nozzle tip sits on the current layer
    tip_y = py0 + cut_y - 1
    if done:
        tip_y = py0 - 6
    tip_y = max(tip_y, 14)
    gantry_y = tip_y - 10
    c.fill(2, gantry_y, 66, gantry_y + 1)
    c.hline(2, 66, gantry_y + 2, False)
    for gx in range(4, 66, 3):
        c.px(gx, gantry_y + 1, False)        # belt teeth
    # toolhead X follows the real X
    fx = st.get('x_frac', 0.5)
    if done:
        fx = 0.9
    hx = AREA_X0 - 4 + int(round(max(0., min(1., fx)) *
                                 (AREA_X1 - AREA_X0 + 8))) - 4
    hx = max(2, min(hx, 66 - 9))
    c.sprite(hx, gantry_y + 1, HEAD)
    nx = hx + 4
    # fan spin in the head (2 frames)
    if int(t * 2) & 1 and not paused:
        c.px(nx, gantry_y + 4, False)
        c.px(nx - 1, gantry_y + 3)
        c.px(nx + 1, gantry_y + 5)
    if not done and not paused and built < 1.:
        ph2 = int(t * 2) % 3
        c.px(nx, tip_y + 1)                    # molten drop on the layer
        if ph2 == 0:
            c.px(nx - 2, tip_y - 1)
            c.px(nx + 2, tip_y - 2)
        elif ph2 == 1:
            c.px(nx + 3, tip_y)
            c.px(nx - 3, tip_y - 2)


def fmt_dur(secs):
    secs = int(max(0, secs))
    h, m = secs // 3600, (secs // 60) % 60
    if h:
        return '%dh%02dm' % (h, m)
    return '%dm%02ds' % (m, secs % 60)


def draw_print(c, st, t, part):
    draw_printer(c, st, t, part)
    x0 = 72
    blink = int(t * 2) & 1
    prog = max(0., min(1., st.get('progress', 0.)))
    if st['scene'] == 'done':
        if blink:
            c.text(x0, 0, 'FATTO!')
        else:
            seg_digit(c, x0, 0, 10, 15, 2, '1')
            seg_digit(c, x0 + 12, 0, 10, 15, 2, '0')
            seg_digit(c, x0 + 24, 0, 10, 15, 2, '0')
            c.text(x0 + 36, 0, '%')
        prog = 1.
    elif st.get('paused') and blink:
        c.text(x0, 0, 'PAUSA')
    else:
        pct = '%3d' % int(prog * 100)
        xx = x0
        for ch in pct:
            seg_digit(c, xx, 0, 10, 15, 2, ch)
            xx += 12
        c.text(xx, 0, '%')
    # progress bar
    c.rect(x0, 17, 127, 20)
    c.fill(x0 + 1, 18, x0 + 1 + int(round((127 - x0 - 2) * prog)) - 1, 19)
    # time: elapsed / remaining
    el = st.get('print_secs', 0)
    if st['scene'] != 'done' and int(t // 4) % 2 and prog > 0.02:
        rem = el / prog - el
        c.text(x0, 22, '-' + fmt_dur(rem))
    else:
        c.text(x0, 22, fmt_dur(el))
    # layer or Z
    if st.get('total_layer'):
        s = 'L%d/%d' % (st.get('layer') or 0, st['total_layer'])
        if len(s) > 7:
            s = '%d/%d' % (st.get('layer') or 0, st['total_layer'])
    else:
        s = 'Z%.1f' % st.get('z', 0.)
    c.text(x0, 35, s[:7])
    msg = st.get('message')
    if msg:
        c.text(x0, 48, marquee(msg, 7, t))
    elif st.get('ext') is not None:
        if int(t // 3) % 2:
            c.text(x0, 48, 'B%3d%s' % (st['bed'], DEG))
        else:
            c.text(x0, 48, 'E%3d%s' % (st['ext'], DEG))


_DEFAULT_PART = []


def render(c, st, t, part=None):
    c.clear()
    sc = st['scene']
    if sc in ('print', 'done'):
        if part is None:
            if not _DEFAULT_PART:
                _DEFAULT_PART.append(default_part())
            part = _DEFAULT_PART[0]
        draw_print(c, st, t, part)
    else:
        draw_clock(c, st, t, sc == 'clock_night')


######################################################################
# Klipper glue
######################################################################

class SV08Screensaver:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.reactor = self.printer.get_reactor()
        self.day_start = config.getint('day_start', 7, minval=0, maxval=23)
        self.day_end = config.getint('day_end', 19, minval=1, maxval=24)
        self.fps_idle = config.getfloat('fps_idle', 2., minval=1.,
                                        maxval=4.)
        self.done_timeout = config.getfloat('done_timeout', 1800., minval=0.)
        self.start_enabled = config.getboolean('enabled', True)
        self.display = self.orig_group = None
        self.active = False
        self.frames = self.errors = 0
        self.last_ms = 0.
        self.scene = 'off'
        self.canvas = None
        self.part = None
        self.part_file = None
        self.part_retry = 0.
        self.last_state = None
        self.done_since = None
        self.axis_min = self.axis_max = None
        self.objs = {}
        self.printer.register_event_handler('klippy:connect',
                                            self._handle_connect)
        gcode = self.printer.lookup_object('gcode')
        gcode.register_command('SCREENSAVER', self.cmd_SCREENSAVER,
                               desc="Enable/disable the SV08 screensaver")
        gcode.register_command('SCREENSAVER_DUMP', self.cmd_SCREENSAVER_DUMP,
                               desc="Save a screensaver frame as PBM")

    def _handle_connect(self):
        disp = self.printer.lookup_object('display', None)
        chip = getattr(disp, 'lcd_chip', None)
        if (chip is None or not hasattr(chip, 'vram')
                or len(chip.vram) != 8 or chip.get_dimensions() != (16, 4)):
            logging.info("sv08_screensaver: no 128x64 framebuffer display,"
                         " disabled")
            return
        self.display = disp
        self.canvas = Canvas(load_font())
        for name in ('print_stats', 'display_status', 'virtual_sdcard',
                     'motion_report', 'toolhead', 'extruder', 'heater_bed',
                     'idle_timeout'):
            self.objs[name] = self.printer.lookup_object(name, None)
        if self.start_enabled:
            self._activate()
        if self.fps_idle > 2.:
            self.reactor.register_timer(self._idle_timer, self.reactor.NOW)

    def _activate(self):
        if self.display is None or self.active:
            return
        if self.display.show_data_group is not self:
            self.orig_group = self.display.show_data_group
        self.display.show_data_group = self
        self.active = True
        self.errors = 0
        logging.info("sv08_screensaver: active (day %d-%d, fps_idle %.1f)",
                     self.day_start, self.day_end, self.fps_idle)

    def _deactivate(self, why):
        if self.display is None or not self.active:
            return
        if self.display.show_data_group is self:
            self.display.show_data_group = self.orig_group
        self.active = False
        self.scene = 'off'
        logging.info("sv08_screensaver: disabled (%s)", why)

    def _idle_timer(self, eventtime):
        try:
            menu = self.display.menu
            if (self.active and self.scene.startswith('clock')
                    and not (menu is not None and menu.is_running())):
                self.display.request_redraw()
        except Exception:
            pass
        return eventtime + 1. / self.fps_idle

    # --- state gathering ---
    def _status(self, name, eventtime):
        o = self.objs.get(name)
        if o is None:
            return {}
        return o.get_status(eventtime)

    def _gather(self, eventtime, force_scene=None, force_prog=None):
        ps = self._status('print_stats', eventtime)
        state = ps.get('state', 'standby')
        if state != self.last_state:
            self.done_since = eventtime if state == 'complete' else None
            self.last_state = state
        ds = self._status('display_status', eventtime)
        lt = time.localtime()
        st = {'now': tuple(lt[:7]), 'message': ds.get('message') or '',
              'progress': ds.get('progress', 0.) or 0.}
        ext = self.objs.get('extruder')
        bed = self.objs.get('heater_bed')
        if ext is not None and bed is not None:
            st['ext'] = int(round(ext.get_status(eventtime)['temperature']))
            st['bed'] = int(round(bed.get_status(eventtime)['temperature']))
        if state in ('printing', 'paused'):
            scene = 'print'
        elif (state == 'complete' and self.done_since is not None
              and eventtime - self.done_since < self.done_timeout):
            scene = 'done'
        elif state == 'error' and force_scene is None:
            return None
        else:
            day = self.day_start <= lt.tm_hour < self.day_end
            scene = 'clock_day' if day else 'clock_night'
        if force_scene is not None:
            scene = {'day': 'clock_day', 'night': 'clock_night'}.get(
                force_scene, force_scene)
        st['scene'] = scene
        if scene in ('print', 'done'):
            st['paused'] = state == 'paused'
            st['print_secs'] = ps.get('print_duration', 0.) or 0.
            info = ps.get('info') or {}
            tl = info.get('total_layer')
            cl = info.get('current_layer')
            if tl:
                st['total_layer'] = tl
                st['layer'] = cl or 0
            if force_prog is not None:
                st['progress'] = force_prog
                st['built'] = force_prog
                if not st['print_secs']:
                    st['print_secs'] = 3600. * force_prog
            elif tl and cl:
                st['built'] = cl / float(tl)
            else:
                st['built'] = st['progress']
            mr = self.objs.get('motion_report')
            th = self.objs.get('toolhead')
            pos = None
            if mr is not None:
                pos = mr.get_status(eventtime).get('live_position')
            if self.axis_max is None and th is not None:
                ts = th.get_status(eventtime)
                self.axis_min = ts['axis_minimum']
                self.axis_max = ts['axis_maximum']
            if pos is not None and self.axis_max is not None:
                span = max(self.axis_max[0] - self.axis_min[0], 1.)
                st['x_frac'] = (pos[0] - self.axis_min[0]) / span
                st['z'] = pos[2]
            if force_prog is not None:
                st['x_frac'] = 0.5 + 0.35 * math.sin(eventtime)
            self._update_part(ps.get('filename') or '', eventtime)
        return st

    def _update_part(self, fname, eventtime):
        if fname == self.part_file and (self.part is not None
                                        or eventtime < self.part_retry):
            return
        self.part_file = fname
        self.part = None
        self.part_retry = eventtime + 30.
        if not fname:
            return
        vsd = self.objs.get('virtual_sdcard')
        root = getattr(vsd, 'sdcard_dirname', None) or os.path.expanduser(
            '~/printer_data/gcodes')
        sub, base = os.path.split(fname)
        stem = os.path.splitext(base)[0]
        pat = os.path.join(root, sub, '.thumbs', glob.escape(stem) + '-*.png')
        cands = []
        for p in glob.glob(pat):
            try:
                wh = p.rsplit('-', 1)[1][:-4].split('x')
                cands.append((int(wh[0]), p))
            except Exception:
                continue
        if not cands:
            return
        cands.sort()
        big = [cp for cp in cands if cp[0] >= 48]
        path = (big[0] if big else cands[-1])[1]
        try:
            self.part = part_from_image(path, AREA_X1 - AREA_X0 + 1, AREA_H)
            logging.info("sv08_screensaver: part image %s", path)
        except Exception:
            logging.exception("sv08_screensaver: thumbnail failed %s", path)
            self.part = None

    # --- display_data group interface ---
    def show(self, display, templates, eventtime):
        t0 = time.time()
        try:
            st = self._gather(eventtime)
            if st is None:
                self.scene = 'standard'
                self.orig_group.show(display, templates, eventtime)
                return
            self.scene = st['scene']
            render(self.canvas, st, eventtime, self.part)
            self.canvas.to_pages(display.lcd_chip.vram,
                                 display.lcd_chip.x_offset)
            self.frames += 1
            self.last_ms = (time.time() - t0) * 1000.
        except Exception:
            self.errors += 1
            if self.errors == 1:
                logging.exception("sv08_screensaver: render error")
            if self.errors >= 3:
                self._deactivate("too many render errors")
            display.lcd_chip.clear()
            self.orig_group.show(display, templates, eventtime)

    def get_status(self, eventtime):
        lt = time.localtime()
        return {'enabled': self.active, 'scene': self.scene,
                'frames': self.frames, 'errors': self.errors,
                'last_render_ms': round(self.last_ms, 2),
                'clock': time.strftime('%H:%M:%S', lt),
                'part_image': self.part is not None}

    def cmd_SCREENSAVER(self, gcmd):
        en = gcmd.get_int('ENABLE', None, minval=0, maxval=1)
        if en == 1:
            self._activate()
        elif en == 0:
            self._deactivate("SCREENSAVER ENABLE=0")
        gcmd.respond_info("sv08_screensaver: enabled=%s scene=%s frames=%d"
                          " errors=%d render=%.2fms" % (
                              self.active, self.scene, self.frames,
                              self.errors, self.last_ms))

    def cmd_SCREENSAVER_DUMP(self, gcmd):
        if self.canvas is None:
            raise gcmd.error("sv08_screensaver: no display")
        scene = gcmd.get('SCENE', None)
        if scene not in (None, 'day', 'night', 'print', 'done'):
            raise gcmd.error("SCENE must be day, night, print or done")
        prog = gcmd.get_float('PROGRESS', None, minval=0., maxval=1.)
        if scene == 'print' and prog is None:
            prog = 0.5
        fname = gcmd.get('FILE', '/tmp/sv08_screensaver.pbm')
        if not fname.endswith('.pbm'):
            raise gcmd.error("FILE must end with .pbm")
        now = self.reactor.monotonic()
        st = self._gather(now, scene, prog if scene in ('print', 'done')
                          else None)
        if st is None:
            raise gcmd.error("printer in error state, nothing to dump")
        c = Canvas(self.canvas.font)
        render(c, st, now, self.part)
        with open(fname, 'wb') as f:
            f.write(c.to_pbm())
        gcmd.respond_info("sv08_screensaver: %s scene=%s time=%02d:%02d:%02d"
                          % (fname, st['scene'], st['now'][3], st['now'][4],
                             st['now'][5]))


def load_config(config):
    return SV08Screensaver(config)


######################################################################
# Offline preview
######################################################################

def _preview(outdir, thumb=None):
    os.makedirs(outdir, exist_ok=True)
    font = load_font()
    part = None
    if thumb:
        part = part_from_image(thumb, AREA_X1 - AREA_X0 + 1, AREA_H)
    now = (2026, 12, 18, 21, 47, 32, 4)
    base = {'now': now, 'message': '', 'ext': 25, 'bed': 24,
            'progress': 0.}
    frames = []
    for i, t in enumerate((100.0, 100.5)):
        frames.append(('day_%d' % i, dict(base, scene='clock_day',
                       now=(2026, 12, 18, 10, 5, 12 + i, 4)), t))
    # night frames across a shooting star
    n = 20
    r = hsh(n + 1000)
    start = n * 11. + (r % 50) / 10.
    for i in range(4):
        frames.append(('night_%d' % i, dict(base, scene='clock_night'),
                       start + 0.4 + i * 0.5))
    for pct in (0, 35, 70, 100):
        frames.append(('print_%03d' % pct, dict(
            base, scene='print', progress=pct / 100., built=pct / 100.,
            print_secs=4980 * pct / 100., x_frac=0.3 + pct / 200.,
            total_layer=240, layer=int(2.4 * pct), ext=215, bed=60), 50.))
    frames.append(('paused', dict(base, scene='print', paused=True,
                                  progress=.42, built=.42, print_secs=2000,
                                  x_frac=.5, ext=215, bed=60), 51.))
    frames.append(('done', dict(base, scene='done', progress=1.,
                                built=1., print_secs=4980, ext=40,
                                bed=35), 50.))
    frames.append(('message', dict(base, scene='clock_day',
                                   message='Ciao Davide! Stampa pronta'),
                   10.))
    for name, st, t in frames:
        c = Canvas(font)
        render(c, st, t, part)
        with open(os.path.join(outdir, name + '.pbm'), 'wb') as f:
            f.write(c.to_pbm())
        try:
            from PIL import Image
            im = Image.new('RGB', (W * 4 + 16, H * 4 + 16), (40, 60, 140))
            px = im.load()
            for x in range(W):
                for y in range(H):
                    col = (235, 240, 255) if c.get(x, y) else (40, 60, 140)
                    for a in range(4):
                        for b in range(4):
                            px[8 + x * 4 + a, 8 + y * 4 + b] = col
            im.save(os.path.join(outdir, name + '.png'))
        except ImportError:
            pass
    print("wrote %d frames to %s" % (len(frames), outdir))


if __name__ == '__main__':
    import sys
    args = sys.argv[1:]
    if args and args[0] == '--preview':
        th = None
        if '--thumb' in args:
            th = args[args.index('--thumb') + 1]
        _preview(args[1] if len(args) > 1 else 'preview', th)
    else:
        print(__doc__ or 'usage: sv08_screensaver.py --preview OUTDIR')
