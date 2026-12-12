"""PDF renderer for the nmdp_docs layout format (see LAYOUT.md).

render_pdf(layout) -> bytes

Pure standard library: embeds Noto Naskh Arabic (Arabic) and Noto Sans
(Latin fallback) as subset CIDFontType2 / Identity-H fonts with ToUnicode
maps, shapes Arabic with contextual presentation forms (GSUB single
substitutions as fallback), applies a simplified bidi algorithm and lays out
the blocks with line wrapping, tables that break across pages with repeated
headers, header/footer on every page, page numbers and a watermark.
"""

import hashlib
import math
import os
import pkgutil
import struct
import unicodedata
import zlib

from . import arabic
from .ttf import TTFont

__all__ = ["render_pdf"]

MM = 72.0 / 25.4
PAGE_SIZES = {"A4": (595.28, 841.89), "A5": (419.53, 595.28), "LETTER": (612.0, 792.0)}
LINE_HEIGHT = 1.5      # line box, in font sizes
ASCENT = 0.97          # baseline offset from the top of the line box
LATIN_ASCENT = 1.08    # same for lines with Latin glyphs only
BORDER_GREY = (0.45, 0.45, 0.45)
LABEL_FILL = (0.925, 0.925, 0.925)

FONT_FILES = {
    ("arabic", False): "NotoNaskhArabic-Regular.ttf",
    ("arabic", True): "NotoNaskhArabic-Bold.ttf",
    ("latin", False): "NotoSans-Regular.ttf",
    ("latin", True): "NotoSans-Bold.ttf",
}
_TTF_CACHE = {}


def _load_font_bytes(fname):
    here = os.path.dirname(os.path.abspath(__file__))
    external = os.environ.get("NMDP_DOC_FONTS_DIR")
    if external:
        bundled = os.path.join(external, fname)
        if os.path.isfile(bundled):
            with open(bundled, "rb") as f:
                return f.read()
    path = os.path.join(here, "fonts", fname)
    try:
        with open(path, "rb") as f:
            return f.read()
    except (IOError, OSError):
        data = pkgutil.get_data(__package__ or __name__.rpartition(".")[0], "fonts/" + fname)
        if data is None:
            raise
        return data


def _ttf(kind, bold):
    key = (kind, bool(bold))
    if key not in _TTF_CACHE:
        _TTF_CACHE[key] = TTFont(_load_font_bytes(FONT_FILES[key]), FONT_FILES[key])
    return _TTF_CACHE[key]


def _color(c, default=(0, 0, 0)):
    if c is None or c == "":
        return default
    if isinstance(c, (tuple, list)):
        return tuple(float(v) for v in c)
    c = str(c).strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return default


def _fmt(v):
    if isinstance(v, int):
        return str(v)
    s = "%.3f" % v
    s = s.rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


# ======================================================================
# Fonts used in the document
# ======================================================================
class _DocFont(object):
    def __init__(self, ttf, res_name, kind):
        self.kind = kind
        self.ttf = ttf
        self.res = res_name
        self.used = {}          # gid -> unicode text
        self.scale = 1000.0 / ttf.units_per_em
        self._gsub_maps = None

    def use(self, gid, text):
        if gid not in self.used:
            self.used[gid] = text

    def form_glyph(self, base_cp, form):
        """Glyph for base_cp in a joining form via GSUB single substitution."""
        if self._gsub_maps is None:
            g = self.ttf.gsub()
            self._gsub_maps = {}
            if g:
                for feat in ("init", "medi", "fina", "isol"):
                    self._gsub_maps[feat] = g.single_map(feat)
        gid = self.ttf.cmap.get(base_cp)
        if gid is None:
            return None
        m = self._gsub_maps.get(form)
        if m:
            return m.get(gid, gid)
        return gid


class _Fonts(object):
    def __init__(self):
        self.fonts = {}
        self.order = []

    def get(self, kind, bold):
        key = (kind, bool(bold))
        if key not in self.fonts:
            f = _DocFont(_ttf(kind, bold), "F%d" % (len(self.order) + 1), kind)
            self.fonts[key] = f
            self.order.append(f)
        return self.fonts[key]


# ======================================================================
# Text: shaping, bidi, measuring, wrapping
# ======================================================================
class _Cluster(object):
    """A drawable unit: one or more glyphs that stay together (a letter
    and its marks, a lam-alef ligature, a Latin character)."""
    __slots__ = ("glyphs", "width", "level", "space", "text", "marks")

    def __init__(self, glyphs, width, level, space, text):
        self.marks = []           # [(font, gid, x offset in em from the cluster origin)]
        self.glyphs = glyphs      # list of [font, gid, dx_before (em)]
        self.width = width        # in em (multiply by size)
        self.level = level
        self.space = space
        self.text = text


def _baseline(vis):
    """Baseline offset (in font sizes) from the top of the line box. Lines
    without any Arabic-font glyph are centred on the Latin cap height."""
    for cl in vis:
        for font, gid, dx in cl.glyphs:
            if font is not None and font.kind == "arabic":
                return ASCENT
    return LATIN_ASCENT


def _is_mark(ch):
    return unicodedata.category(ch) in ("Mn", "Me")


class _Text(object):
    def __init__(self, fonts, rtl):
        self.fonts = fonts
        self.rtl = rtl
        self._cache = {}

    def clusters(self, text, bold=False):
        key = (text, bool(bold))
        c = self._cache.get(key)
        if c is None:
            c = self._shape(text, bold)
            self._cache[key] = c
        return c

    def _pick_font(self, ch, odd):
        ar = self.fonts.get("arabic", self._bold)
        if arabic.is_arabic(ch):
            return ar
        cp = ord(ch)
        la_ttf = _ttf("latin", self._bold)
        if odd and cp in ar.ttf.cmap:
            return ar
        if cp in la_ttf.cmap:
            return self.fonts.get("latin", self._bold)
        if cp in ar.ttf.cmap:
            return ar
        return self.fonts.get("latin", self._bold)

    def _shape(self, text, bold):
        self._bold = bool(bold)
        text = text.replace("\t", " ").replace("\r", "")
        levels = arabic.bidi_levels(text, self.rtl)
        out = []
        for sc in arabic.shape(text):
            lvl = levels[sc.start]
            ch = sc.text[0]
            if unicodedata.category(ch) == "Cf":
                continue           # LRM/RLM/ZWJ/ZWNJ/BOM: affect bidi/joining only
            if _is_mark(ch) and out and not out[-1].space:
                self._attach_mark(out[-1], ch, sc)
                continue
            odd = lvl % 2 == 1
            disp_ch = arabic.mirror(ch) if (odd and not sc.form and len(sc.text) == 1) else ch
            font = self._pick_font(disp_ch, odd)
            ttf = font.ttf
            gids = []
            if sc.form:
                gid = ttf.cmap.get(sc.display)
                if gid is None:
                    if sc.lig:
                        # no ligature glyph: draw lam + alef in their forms
                        lf = "medi" if sc.form == "fina" else "init"
                        g1 = font.form_glyph(sc.base[0], lf) or 0
                        g2 = font.form_glyph(sc.base[1], "fina") or 0
                        gids = [(g1, sc.text[0]), (g2, sc.text[1])]
                    else:
                        gid = font.form_glyph(sc.base[0], sc.form)
                if not gids:
                    # Extractors (poppler, pdf.js) reverse right-to-left runs
                    # glyph by glyph; store the ligature's text reversed so the
                    # extracted text comes out in logical order.
                    t = sc.text[::-1] if (sc.lig and odd) else sc.text
                    gids = [(gid or 0, t)]
            else:
                gids = [(ttf.cmap.get(ord(disp_ch), 0), disp_ch)]
            glyphs = []
            width = 0.0
            for gid, t in gids:
                font.use(gid, t)
                glyphs.append([font, gid, 0.0])
                width += ttf.advance(gid) / float(ttf.units_per_em)
            space = ch in (" ", "　") or (unicodedata.category(ch) == "Zs" and ch != " ")
            out.append(_Cluster(glyphs, width, lvl, space, sc.text))
        return out

    def _attach_mark(self, cl, ch, sc):
        """Combining marks are drawn as vector outlines centred over the base
        glyph (no GPOS: horizontal centring only). Not being text, they do
        not disturb copied/extracted text (which then reads without
        harakat, e.g. "يوما" for "يوماً")."""
        base_font, base_gid, _ = cl.glyphs[0]
        font = base_font if ord(ch) in base_font.ttf.cmap else self.fonts.get("arabic", self._bold)
        ttf = font.ttf
        gid = ttf.cmap.get(ord(ch), 0)
        bb = base_font.ttf.glyph_bbox(base_gid)
        mb = ttf.glyph_bbox(gid)
        upm_b = float(base_font.ttf.units_per_em)
        base_c = ((bb[0] + bb[2]) / 2.0 if bb else base_font.ttf.advance(base_gid) / 2.0) / upm_b
        mark_c = ((mb[0] + mb[2]) / 2.0 if mb else 0.0) / float(ttf.units_per_em)
        cl.marks.append((font, gid, base_c - mark_c))
        cl.text += ch

    # ---------------------------------------------------------- measuring
    @staticmethod
    def width(clusters, size):
        return sum(c.width for c in clusters) * size

    def wrap(self, text, size, max_width, bold=False):
        """Wrap one paragraph (no newlines) into lines of logical clusters."""
        cls = self.clusters(text, bold)
        if not cls:
            return [[]]
        maxw = max_width / float(size) if size else 0
        # split into words / spaces
        tokens = []
        cur = []
        for c in cls:
            if c.space:
                if cur:
                    tokens.append(cur)
                    cur = []
                tokens.append([c])
            else:
                cur.append(c)
        if cur:
            tokens.append(cur)
        lines = []
        line = []
        w = 0.0
        for tok in tokens:
            tw = sum(c.width for c in tok)
            is_space = tok[0].space
            if is_space:
                if line:
                    line.extend(tok)
                    w += tw
                continue
            # width of line without trailing spaces
            trail = 0.0
            for c in reversed(line):
                if not c.space:
                    break
                trail += c.width
            if line and w + tw > maxw + 1e-9 and (w - trail) > 0:
                lines.append(line)
                line = []
                w = 0.0
            if tw > maxw + 1e-9:
                # break an over-long word character by character
                for c in tok:
                    if line and w + c.width > maxw + 1e-9 and any(not x.space for x in line):
                        lines.append(line)
                        line = []
                        w = 0.0
                    line.append(c)
                    w += c.width
            else:
                line.extend(tok)
                w += tw
        lines.append(line)
        return lines

    @staticmethod
    def visual(line):
        """Strip edge spaces and reorder a line of logical clusters (L1/L2)."""
        s, e = 0, len(line)
        while s < e and line[s].space:
            s += 1
        while e > s and line[e - 1].space:
            e -= 1
        seg = line[s:e]
        order = arabic.reorder([c.level for c in seg])
        return [seg[i] for i in order]


def _outline_ops(ttf, gid, size, x, y):
    """PDF path operators for a glyph outline at (x, y) (PDF coordinates)."""
    ops = []
    sc = size / float(ttf.units_per_em)
    for contour in ttf.glyph_contours(gid):
        ops.extend(_contour_ops(contour, sc, x, y))
    return ops


def _contour_ops(pts, sc, ox, oy):
    n = len(pts)
    if n < 2:
        return []
    pts = [(x * sc + ox, y * sc + oy, on) for x, y, on in pts]
    full = []
    for i in range(n):
        cur, nxt = pts[i], pts[(i + 1) % n]
        full.append(cur)
        if not cur[2] and not nxt[2]:
            full.append(((cur[0] + nxt[0]) / 2.0, (cur[1] + nxt[1]) / 2.0, True))
    k = next((i for i, p in enumerate(full) if p[2]), 0)
    full = full[k:] + full[:k]
    m = len(full)
    ops = ["%s %s m" % (_fmt(full[0][0]), _fmt(full[0][1]))]
    cx, cy = full[0][0], full[0][1]
    i = 1
    while i <= m:
        p = full[i % m]
        if p[2]:
            ops.append("%s %s l" % (_fmt(p[0]), _fmt(p[1])))
            cx, cy = p[0], p[1]
            i += 1
        else:
            e = full[(i + 1) % m]
            c1 = (cx + 2.0 / 3 * (p[0] - cx), cy + 2.0 / 3 * (p[1] - cy))
            c2 = (e[0] + 2.0 / 3 * (p[0] - e[0]), e[1] + 2.0 / 3 * (p[1] - e[1]))
            ops.append("%s %s %s %s %s %s c" % (_fmt(c1[0]), _fmt(c1[1]), _fmt(c2[0]), _fmt(c2[1]),
                                                _fmt(e[0]), _fmt(e[1])))
            cx, cy = e[0], e[1]
            i += 2
    ops.append("h")
    return ops


# ======================================================================
# Images
# ======================================================================
def _png_unfilter(raw, width, height, bpp_bits, channels):
    bpp = max(1, (bpp_bits * channels) // 8)
    stride = (width * bpp_bits * channels + 7) // 8
    out = bytearray(stride * height)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        ft = raw[pos]
        line = bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        if ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                pa = abs(b - c)
                pb = abs(a - c)
                pc = abs(a + b - 2 * c)
                if pa <= pb and pa <= pc:
                    pr = a
                elif pb <= pc:
                    pr = b
                else:
                    pr = c
                line[i] = (line[i] + pr) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return bytes(out), pos


def _png_decode_raw(idat, width, height, bitdepth, channels, interlace):
    """Return unfiltered, non-interlaced sample rows (packed, no filter bytes)."""
    raw = zlib.decompress(idat)
    if not interlace:
        return _png_unfilter(raw, width, height, bitdepth, channels)[0]
    # Adam7
    passes = [(0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
              (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2)]
    bits = bitdepth * channels
    stride = (width * bits + 7) // 8
    full = bytearray(stride * height)
    pos = 0
    for x0, y0, dx, dy in passes:
        pw = (width - x0 + dx - 1) // dx if width > x0 else 0
        ph = (height - y0 + dy - 1) // dy if height > y0 else 0
        if pw == 0 or ph == 0:
            continue
        data, used = _png_unfilter(raw[pos:], pw, ph, bitdepth, channels)
        pos += used
        pstride = (pw * bits + 7) // 8
        for j in range(ph):
            row = data[j * pstride:(j + 1) * pstride]
            y = y0 + j * dy
            for i in range(pw):
                x = x0 + i * dx
                if bits >= 8:
                    b = bits // 8
                    full[y * stride + x * b:y * stride + x * b + b] = row[i * b:i * b + b]
                else:
                    v = (row[(i * bits) // 8] >> (8 - bits - (i * bits) % 8)) & ((1 << bits) - 1)
                    bi = y * stride + (x * bits) // 8
                    sh = 8 - bits - (x * bits) % 8
                    full[bi] = (full[bi] & ~(((1 << bits) - 1) << sh)) | (v << sh)
    return bytes(full)


def _parse_png(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos = 8
    ihdr = None
    plte = None
    trns = None
    idat = bytearray()
    while pos + 8 <= len(data):
        ln, = struct.unpack(">I", data[pos:pos + 4])
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            plte = body
        elif typ == b"tRNS":
            trns = body
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    if ihdr is None:
        raise ValueError("PNG without IHDR")
    w, h, bd, ct, comp, filt, inter = ihdr
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    img = {"Width": w, "Height": h}
    smask = None
    if ct in (4, 6):
        raw = _png_decode_raw(bytes(idat), w, h, bd, channels, inter)
        b = bd // 8
        px = channels * b
        ncol = channels - 1
        colour = bytearray()
        alpha = bytearray()
        stride = w * px
        for y in range(h):
            row = raw[y * stride:(y + 1) * stride]
            cs = bytearray(w * ncol * b)
            al = bytearray(w * b)
            for x in range(w):
                p0 = x * px
                cs[x * ncol * b:(x + 1) * ncol * b] = row[p0:p0 + ncol * b]
                al[x * b:(x + 1) * b] = row[p0 + ncol * b:p0 + px]
            colour += cs
            alpha += al
        img["ColorSpace"] = "/DeviceGray" if ncol == 1 else "/DeviceRGB"
        img["BitsPerComponent"] = bd
        stream = zlib.compress(bytes(colour), 6)
        smask = ({"Width": w, "Height": h, "ColorSpace": "/DeviceGray", "BitsPerComponent": bd},
                 zlib.compress(bytes(alpha), 6))
        return img, stream, "/FlateDecode", None, smask, None
    img["BitsPerComponent"] = bd
    mask = None
    if ct == 3:
        if plte is None:
            raise ValueError("palette PNG without PLTE")
        n = len(plte) // 3
        img["ColorSpace"] = "[/Indexed /DeviceRGB %d <%s>]" % (n - 1, plte[:n * 3].hex())
        if trns:
            # per-index alpha -> soft mask
            raw = _png_decode_raw(bytes(idat), w, h, bd, 1, inter)
            stride = (w * bd + 7) // 8
            alpha = bytearray(w * h)
            lut = list(trns) + [255] * (256 - len(trns))
            for y in range(h):
                row = raw[y * stride:(y + 1) * stride]
                for x in range(w):
                    if bd == 8:
                        v = row[x]
                    else:
                        v = (row[(x * bd) // 8] >> (8 - bd - (x * bd) % 8)) & ((1 << bd) - 1)
                    alpha[y * w + x] = lut[v]
            smask = ({"Width": w, "Height": h, "ColorSpace": "/DeviceGray", "BitsPerComponent": 8},
                     zlib.compress(bytes(alpha), 6))
    elif ct == 0:
        img["ColorSpace"] = "/DeviceGray"
        if trns and len(trns) >= 2:
            v = struct.unpack(">H", trns[:2])[0]
            mask = "[%d %d]" % (v, v)
    else:
        img["ColorSpace"] = "/DeviceRGB"
        if trns and len(trns) >= 6:
            r, g, b = struct.unpack(">HHH", trns[:6])
            mask = "[%d %d %d %d %d %d]" % (r, r, g, g, b, b)
    if inter:
        raw = _png_decode_raw(bytes(idat), w, h, bd, channels, inter)
        return img, zlib.compress(raw, 6), "/FlateDecode", None, smask, mask
    parms = "<< /Predictor 15 /Colors %d /BitsPerComponent %d /Columns %d >>" % (channels, bd, w)
    return img, bytes(idat), "/FlateDecode", parms, smask, mask


def _parse_jpeg(data):
    if data[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    pos = 2
    adobe = False
    while pos < len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        pos += 2
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        ln, = struct.unpack(">H", data[pos:pos + 2])
        if marker == 0xEE and data[pos + 2:pos + 7] == b"Adobe":
            adobe = True
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            bpc = data[pos + 2]
            h, w = struct.unpack(">HH", data[pos + 3:pos + 7])
            nc = data[pos + 7]
            cs = {1: "/DeviceGray", 3: "/DeviceRGB", 4: "/DeviceCMYK"}.get(nc, "/DeviceRGB")
            img = {"Width": w, "Height": h, "ColorSpace": cs, "BitsPerComponent": bpc}
            if nc == 4 and adobe:
                img["Decode"] = "[1 0 1 0 1 0 1 0]"
            return img, bytes(data), "/DCTDecode", None, None, None
        pos += ln
    raise ValueError("JPEG without SOF marker")


def _image_info(data):
    data = bytes(data)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return _parse_png(data)
    if data[:2] == b"\xff\xd8":
        return _parse_jpeg(data)
    raise ValueError("unsupported image format (PNG or JPEG expected)")


# ======================================================================
# Canvas: drawing operators for one page
# ======================================================================
class _Canvas(object):
    def __init__(self, doc, width, height):
        self.doc = doc
        self.w = width
        self.h = height
        self.ops = []

    def y(self, ytop):
        return self.h - ytop

    def rect(self, x, ytop, w, h, fill=None, stroke=None, lw=0.5):
        if fill is None and stroke is None:
            return
        o = ["q"]
        if fill is not None:
            o.append("%s %s %s rg" % tuple(_fmt(v) for v in fill))
        if stroke is not None:
            o.append("%s %s %s RG %s w" % (tuple(_fmt(v) for v in stroke) + (_fmt(lw),)))
        o.append("%s %s %s %s re" % (_fmt(x), _fmt(self.y(ytop + h)), _fmt(w), _fmt(h)))
        o.append("B" if (fill is not None and stroke is not None) else ("f" if fill is not None else "S"))
        o.append("Q")
        self.ops.append(" ".join(o))

    def line(self, x1, y1, x2, y2, color=(0, 0, 0), lw=0.5, dash=None):
        o = "q %s %s %s RG %s w %s%s %s m %s %s l S Q" % (
            _fmt(color[0]), _fmt(color[1]), _fmt(color[2]), _fmt(lw),
            ("[%s] 0 d " % " ".join(_fmt(d) for d in dash)) if dash else "",
            _fmt(x1), _fmt(self.y(y1)), _fmt(x2), _fmt(self.y(y2)))
        self.ops.append(o)

    def text(self, visual, x, baseline, size, color=(0, 0, 0)):
        """Draw a visual-order list of clusters starting at x (left)."""
        if not visual:
            return
        parts = ["BT", "%s %s %s rg" % tuple(_fmt(v) for v in color),
                 "1 0 0 1 %s %s Tm" % (_fmt(x), _fmt(self.y(baseline)))]
        cur_font = None
        tj = []
        marks = []
        pen = x

        def flush():
            if tj:
                parts.append("[%s] TJ" % "".join(tj))
                del tj[:]

        for cl in visual:
            for font, gid, dx in cl.glyphs:
                if font is not cur_font:
                    flush()
                    parts.append("/%s %s Tf" % (font.res, _fmt(size)))
                    cur_font = font
                if dx:
                    tj.append(" %s " % _fmt(-dx * 1000.0))
                tj.append("<%04X>" % gid)
            for font, gid, off in cl.marks:
                marks.extend(_outline_ops(font.ttf, gid, size, pen + off * size, self.y(baseline)))
            pen += cl.width * size
        flush()
        parts.append("ET")
        self.ops.append(" ".join(parts))
        if marks:
            self.ops.append("q %s %s %s rg %s f Q" % (tuple(_fmt(v) for v in color) + (" ".join(marks),)))

    def image(self, name, x, ytop, w, h):
        self.ops.append("q %s 0 0 %s %s %s cm /%s Do Q" % (
            _fmt(w), _fmt(h), _fmt(x), _fmt(self.y(ytop + h)), name))

    def raw(self, s):
        self.ops.append(s)


# ======================================================================
# Layout atoms
# ======================================================================
class _Atom(object):
    """A vertically indivisible piece of content."""
    kind = "content"

    def __init__(self, height, draw=None, collapsible=False):
        self.h = height
        self._draw = draw
        self.collapsible = collapsible
        self.header = None          # table header atom to repeat
        self.keep_with_next = False

    def draw(self, canvas, x, ytop, width):
        if self._draw:
            self._draw(canvas, x, ytop, width)


class _PageBreak(_Atom):
    kind = "pagebreak"

    def __init__(self):
        _Atom.__init__(self, 0)


class _Doc(object):
    def __init__(self, layout):
        self.layout = layout or {}
        page = dict(self.layout.get("page") or {})
        size = str(page.get("size") or "A4").upper()
        w, h = PAGE_SIZES.get(size, PAGE_SIZES["A4"])
        if page.get("landscape"):
            w, h = h, w
        self.pw, self.ph = w, h
        m = page.get("margins_mm") or [15, 15, 15, 15]
        if isinstance(m, (int, float)):
            m = [m] * 4
        m = list(m) + [15] * (4 - len(m))
        self.mt, self.mr, self.mb, self.ml = [float(v) * MM for v in m[:4]]
        self.size = float(page.get("font_size") or 11)
        self.rtl = page.get("rtl", True) is not False
        self.accent = _color(page.get("color") or "0B6E4F")
        self.page_numbers = page.get("page_numbers", True)
        self.watermark = page.get("watermark")
        self.background = _color(page["background"]) if page.get("background") else None
        self.watermark_color = _color(page.get("watermark_color"), (0.86, 0.86, 0.86))
        self.fonts = _Fonts()
        self.text = _Text(self.fonts, self.rtl)
        self.images = {}            # sha1 -> (name, info)
        self.image_order = []

    # ------------------------------------------------------------ helpers
    def default_align(self):
        return "right" if self.rtl else "left"

    def resolve_align(self, align):
        a = (align or self.default_align()).lower()
        if a == "justify":
            a = self.default_align()
        if a == "start":
            a = self.default_align()
        if a == "end":
            a = "left" if self.rtl else "right"
        return a if a in ("left", "right", "center") else self.default_align()

    def lines_for(self, text, size, width, bold=False):
        """Wrapped visual lines for a text that may contain newlines."""
        text = "" if text is None else str(text)
        out = []
        for para in text.split("\n"):
            for ln in self.text.wrap(para, size, max(width, 1.0), bold):
                vis = self.text.visual(ln)
                out.append((vis, _Text.width(vis, size)))
        return out

    def draw_lines(self, canvas, lines, x, ytop, width, size, align, color):
        lh = size * LINE_HEIGHT
        for i, (vis, w) in enumerate(lines):
            if align == "center":
                lx = x + (width - w) / 2.0
            elif align == "left":
                lx = x
            else:
                lx = x + width - w
            canvas.text(vis, lx, ytop + i * lh + size * _baseline(vis), size, color)

    def image_ref(self, data):
        key = hashlib.sha1(bytes(data)).hexdigest()
        if key not in self.images:
            info = _image_info(data)
            name = "Im%d" % (len(self.image_order) + 1)
            self.images[key] = (name, info)
            self.image_order.append(key)
        return self.images[key]

    # ------------------------------------------------------------ blocks
    def layout_blocks(self, blocks, width):
        atoms = []
        for b in blocks or []:
            if not isinstance(b, dict):
                continue
            fn = getattr(self, "_b_" + str(b.get("type", "")).lower(), None)
            if fn is None:
                continue
            atoms.extend(fn(b, width))
        return atoms

    def _text_block(self, text, size, bold, align, color, width, gap):
        lines = self.lines_for(text, size, width, bold)
        lh = size * LINE_HEIGHT
        atoms = []
        for ln in lines:
            def draw(c, x, y, w, ln=ln):
                self.draw_lines(c, [ln], x, y, w, size, align, color)
            atoms.append(_Atom(lh, draw))
        if gap:
            atoms.append(_Atom(gap, collapsible=True))
        return atoms

    def _b_heading(self, b, width):
        size = float(b.get("size") or max(self.size + 5, 14))
        align = self.resolve_align(b.get("align") or "center")
        color = _color(b.get("color"))
        atoms = [_Atom(size * 0.25, collapsible=True)]
        atoms += self._text_block(b.get("text", ""), size, True, align, color, width, size * 0.35)
        lines = [a for a in atoms if not a.collapsible]
        if lines:
            lines[-1].keep_with_next = True    # do not strand a heading at the page end
        return atoms

    def _b_para(self, b, width):
        size = float(b.get("size") or self.size)
        align = self.resolve_align(b.get("align"))
        color = _color(b.get("color"))
        return self._text_block(b.get("text", ""), size, bool(b.get("bold")), align, color,
                                width, size * 0.3)

    def _b_spacer(self, b, width):
        return [_Atom(float(b.get("mm") or 4) * MM, collapsible=True)]

    def _b_rule(self, b, width):
        color = _color(b.get("color"), self.accent)
        lw = float(b.get("thickness") or 1.0)

        def draw(c, x, y, w):
            if b.get("double"):
                c.line(x, y + 2.5, x + w, y + 2.5, color, lw)
                c.line(x, y + 5.5, x + w, y + 5.5, color, lw)
            else:
                c.line(x, y + 4, x + w, y + 4, color, lw)
        return [_Atom(8, draw)]

    def _b_pagebreak(self, b, width):
        return [_PageBreak()]

    def _b_image(self, b, width):
        data = b.get("data")
        if not data:
            return []
        name, info = self.image_ref(data)
        iw, ih = info[0]["Width"], info[0]["Height"]
        w = b.get("width_mm")
        h = b.get("height_mm")
        if w and h:
            w, h = float(w) * MM, float(h) * MM
        elif w:
            w = float(w) * MM
            h = w * ih / float(iw)
        elif h:
            h = float(h) * MM
            w = h * iw / float(ih)
        else:
            w, h = iw * 0.75, ih * 0.75
        if w > width:
            h = h * width / w
            w = width
        align = self.resolve_align(b.get("align") or "center")

        def draw(c, x, y, cw):
            if align == "center":
                ix = x + (cw - w) / 2.0
            elif align == "left":
                ix = x
            else:
                ix = x + cw - w
            c.image(name, ix, y, w, h)
        return [_Atom(h, draw), _Atom(2, collapsible=True)]

    def _columns(self, width, widths, n):
        ws = list(widths or [])[:n]
        ws = [float(v) if v else 1.0 for v in ws] + [1.0] * (n - len(ws))
        tot = sum(ws) or 1.0
        cols = [width * v / tot for v in ws]
        # x offsets (relative to the block's left edge); RTL: first on the right
        xs = []
        acc = 0.0
        for cw in cols:
            if self.rtl:
                xs.append(width - acc - cw)
            else:
                xs.append(acc)
            acc += cw
        return cols, xs

    def _cell_layout(self, text, size, width, bold, pad_x):
        lines = self.lines_for(text, size, width - 2 * pad_x, bold)
        return lines

    def _b_table(self, b, width):
        headers = [("" if h is None else str(h)) for h in (b.get("headers") or [])]
        rows = b.get("rows") or []
        n = max([len(headers)] + [len(r) for r in rows] + [0])
        if n == 0:
            return []
        size = float(b.get("font_size") or self.size)
        cols, xs = self._columns(width, b.get("widths"), n)
        aligns = list(b.get("align") or [])
        aligns = [self.resolve_align(a) for a in aligns] + [self.default_align()] * (n - len(aligns))
        pad_x, pad_y = max(1.5, size * 0.3), max(1.2, size * 0.22)
        lh = size * LINE_HEIGHT
        accent = self.accent
        atoms = []

        def make_row(cells, header):
            laid = []
            hmax = 1
            for i in range(n):
                t = cells[i] if i < len(cells) else ""
                t = "" if t is None else str(t)
                lines = self._cell_layout(t, size, cols[i], header, pad_x)
                laid.append(lines)
                hmax = max(hmax, len(lines))
            rh = hmax * lh + 2 * pad_y

            def draw(c, x, y, w):
                if header:
                    c.rect(x, y, w, rh, fill=accent)
                for i in range(n):
                    cx = x + xs[i]
                    c.rect(cx, y, cols[i], rh, stroke=BORDER_GREY, lw=0.4)
                    lines = laid[i]
                    off = (rh - 2 * pad_y - len(lines) * lh) / 2.0
                    al = "center" if header else aligns[i]
                    self.draw_lines(c, lines, cx + pad_x, y + pad_y + off, cols[i] - 2 * pad_x,
                                    size, al, (1, 1, 1) if header else (0, 0, 0))
            return _Atom(rh, draw)

        head = None
        if headers:
            head = make_row(headers, True)
            head.keep_with_next = True
            atoms.append(head)
        repeat = b.get("repeat_header", True) and head is not None
        for r in rows:
            a = make_row(list(r), False)
            if repeat:
                a.header = head
            atoms.append(a)
        atoms.append(_Atom(size * 0.6, collapsible=True))
        return atoms

    def _b_kv(self, b, width):
        pairs = [list(p) + ["", ""] for p in (b.get("rows") or [])]
        if not pairs:
            return []
        ncol = max(1, int(b.get("cols") or 2))
        size = float(b.get("font_size") or self.size)
        pair_w = width / float(ncol)
        lab_frac = float(b.get("label_ratio") or (0.36 if ncol > 1 else 0.3))
        lab_w = pair_w * lab_frac
        val_w = pair_w - lab_w
        pad_x, pad_y = max(2.0, size * 0.35), max(1.5, size * 0.25)
        lh = size * LINE_HEIGHT
        atoms = []
        for r0 in range(0, len(pairs), ncol):
            chunk = pairs[r0:r0 + ncol]
            cells = []          # (x_rel, w, lines, is_label)
            for k in range(ncol):
                if self.rtl:
                    px = width - (k + 1) * pair_w
                    lx, vx = px + val_w, px
                else:
                    px = k * pair_w
                    lx, vx = px, px + lab_w
                if k < len(chunk):
                    lab, val = chunk[k][0], chunk[k][1]
                else:
                    lab, val = "", ""
                lab = "" if lab is None else str(lab)
                val = "" if val is None else str(val)
                cells.append((lx, lab_w, self._cell_layout(lab, size, lab_w, True, pad_x), True))
                cells.append((vx, val_w, self._cell_layout(val, size, val_w, False, pad_x), False))
            rh = max(len(c[2]) for c in cells) * lh + 2 * pad_y

            def draw(c, x, y, w, cells=cells, rh=rh):
                for cx, cw, lines, is_label in cells:
                    c.rect(x + cx, y, cw, rh, fill=LABEL_FILL if is_label else None,
                           stroke=BORDER_GREY, lw=0.4)
                    off = (rh - 2 * pad_y - len(lines) * lh) / 2.0
                    self.draw_lines(c, lines, x + cx + pad_x, y + pad_y + off, cw - 2 * pad_x,
                                    size, self.default_align(), (0, 0, 0))
            atoms.append(_Atom(rh, draw))
        atoms.append(_Atom(size * 0.6, collapsible=True))
        return atoms

    def _b_row(self, b, width):
        cells = b.get("cells") or []
        n = len(cells)
        if n == 0:
            return []
        border = bool(b.get("border"))
        border_color = _color(b.get("border_color"), BORDER_GREY)
        gap = 4.0
        cols, xs = self._columns(width, b.get("widths"), n)
        pad = 3.0 if border else 0.0
        laid = []
        for i, blocks in enumerate(cells):
            inner = max(cols[i] - 2 * pad - (gap if n > 1 and not border else 0), 1.0)
            ats = self.layout_blocks(blocks or [], inner)
            # drop trailing collapsible spacing
            while ats and ats[-1].collapsible:
                ats.pop()
            while ats and ats[0].collapsible:
                ats.pop(0)
            laid.append((ats, sum(a.h for a in ats), inner))
        rh = max(l[1] for l in laid) + 2 * pad
        valign = (b.get("valign") or "middle").lower()

        def draw(c, x, y, w):
            for i in range(n):
                ats, ch, inner = laid[i]
                cx = x + xs[i]
                if border:
                    c.rect(cx, y, cols[i], rh, stroke=border_color, lw=0.5)
                ix = cx + (cols[i] - inner) / 2.0
                if valign == "top":
                    cy = y + pad
                elif valign == "bottom":
                    cy = y + rh - pad - ch
                else:
                    cy = y + (rh - ch) / 2.0
                for a in ats:
                    a.draw(c, ix, cy, inner)
                    cy += a.h
        return [_Atom(rh, draw)] + ([] if b.get("flush") else [_Atom(3, collapsible=True)])

    def _b_signatures(self, b, width):
        items = b.get("items") or []
        n = len(items)
        if n == 0:
            return []
        size = self.size
        lh = size * LINE_HEIGHT
        cols, xs = self._columns(width, None, n)
        sign_h = 14 * MM
        laid = []
        for i, it in enumerate(items):
            it = it or {}
            t = self.lines_for(it.get("title", ""), size, cols[i] - 8, True)
            nm = self.lines_for(it.get("name", ""), size, cols[i] - 8, False)
            laid.append((t, nm))
        th = max(len(l[0]) for l in laid) * lh
        nh = max(len(l[1]) for l in laid) * lh
        h = 4 + th + sign_h + nh + 4

        def draw(c, x, y, w):
            for i in range(n):
                t, nm = laid[i]
                cx = x + xs[i]
                self.draw_lines(c, t, cx + 4, y + 4, cols[i] - 8, size, "center", (0, 0, 0))
                ly = y + 4 + th + sign_h - 7
                lw = cols[i] * 0.6
                c.line(cx + (cols[i] - lw) / 2.0, ly, cx + (cols[i] + lw) / 2.0, ly,
                       (0.3, 0.3, 0.3), 0.6, dash=[2, 1.5])
                self.draw_lines(c, nm, cx + 4, y + 4 + th + sign_h, cols[i] - 8, size, "center",
                                (0, 0, 0))
        return [_Atom(4, collapsible=True), _Atom(h, draw)]

    # ------------------------------------------------------------ pages
    def render(self):
        content_w = self.pw - self.ml - self.mr
        header_atoms = self._strip(self.layout_blocks(self.layout.get("header") or [], content_w))
        footer_atoms = self._strip(self.layout_blocks(self.layout.get("footer") or [], content_w))
        hh = sum(a.h for a in header_atoms)
        fh = sum(a.h for a in footer_atoms)
        pn_size = max(self.size - 2, 7)
        pn_h = pn_size * LINE_HEIGHT if self.page_numbers else 0
        gap = 4.0
        body_top = self.mt + (hh + gap if header_atoms else 0)
        body_bottom = self.ph - self.mb - fh - pn_h - (gap if (footer_atoms or pn_h) else 0)
        if body_bottom - body_top < 72:
            body_bottom = body_top + 72
        body = self.layout_blocks(self.layout.get("body") or [], content_w)

        # ---- paginate
        pages = [[]]
        y = body_top

        def new_page():
            pages.append([])
            return body_top

        i = 0
        while i < len(body):
            a = body[i]
            if a.kind == "pagebreak":
                y = new_page()
                i += 1
                continue
            if a.collapsible and (not pages[-1] or y + a.h > body_bottom):
                i += 1
                continue
            need = a.h
            if a.keep_with_next:
                j = i + 1
                while j < len(body) and body[j].collapsible:
                    need += body[j].h
                    j += 1
                if j < len(body) and body[j].kind != "pagebreak":
                    need += body[j].h
            if y + need > body_bottom + 0.01 and pages[-1]:
                y = new_page()
                if a.header is not None:
                    pages[-1].append((a.header, y))
                    y += a.header.h
            pages[-1].append((a, y))
            y += a.h
            i += 1
        if not pages[-1] and len(pages) > 1:
            pages.pop()
        total = len(pages)

        # ---- draw
        self._wm = self._watermark_ops(str(self.watermark)) if self.watermark else None
        page_streams = []
        for pno, placed in enumerate(pages, 1):
            cv = _Canvas(self, self.pw, self.ph)
            if self.background is not None:
                cv.rect(0, 0, self.pw, self.ph, fill=self.background)
            if self._wm is not None:
                cv.raw("/WM Do")
            yy = self.mt
            for a in header_atoms:
                a.draw(cv, self.ml, yy, content_w)
                yy += a.h
            for a, ay in placed:
                a.draw(cv, self.ml, ay, content_w)
            yy = self.ph - self.mb - pn_h - fh
            for a in footer_atoms:
                a.draw(cv, self.ml, yy, content_w)
                yy += a.h
            if self.page_numbers:
                txt = "صفحة %d من %d" % (pno, total) if self.rtl else "Page %d of %d" % (pno, total)
                lines = self.lines_for(txt, pn_size, content_w)
                self.draw_lines(cv, lines, self.ml, self.ph - self.mb - pn_h, content_w, pn_size,
                                "center", (0.25, 0.25, 0.25))
            page_streams.append("\n".join(cv.ops).encode("latin-1"))
        return self._write(page_streams)

    @staticmethod
    def _strip(atoms):
        while atoms and atoms[-1].collapsible:
            atoms.pop()
        while atoms and atoms[0].collapsible:
            atoms.pop(0)
        return atoms

    def _watermark_ops(self, text):
        """Large light-grey diagonal text drawn as glyph outlines (vector
        paths, not text) so it never pollutes copied/extracted text."""
        cls = self.text.clusters(text, True)
        vis = self.text.visual(cls)
        em = _Text.width(vis, 1.0) or 1.0
        diag = math.hypot(self.pw, self.ph)
        size = min(diag * 0.62 / em, self.ph * 0.16)
        ang = math.atan2(self.ph, self.pw)
        ca, sa = math.cos(ang), math.sin(ang)
        ops = ["q %s %s %s rg %s %s %s %s %s %s cm" % (
            *(_fmt(v) for v in self.watermark_color), _fmt(ca), _fmt(sa), _fmt(-sa), _fmt(ca), _fmt(self.pw / 2.0), _fmt(self.ph / 2.0))]
        x = -em * size / 2.0
        y = -size * 0.3
        for cl in vis:
            for font, gid, off in cl.marks:
                ops.extend(_outline_ops(font.ttf, gid, size, x + off * size, y))
            for font, gid, dx in cl.glyphs:
                x += dx * size
                ops.extend(_outline_ops(font.ttf, gid, size, x, y))
                x += font.ttf.advance(gid) * size / float(font.ttf.units_per_em)
        ops.append("f Q")
        return "\n".join(ops).encode("latin-1")

    # ------------------------------------------------------------ writer
    def _write(self, page_streams):
        objs = []

        def add(body):
            objs.append(body)
            return len(objs)

        def stream_obj(dict_entries, data, compress=True):
            if compress:
                data = zlib.compress(data, 6)
                dict_entries = dict_entries + " /Filter /FlateDecode"
            return (b"<< " + dict_entries.encode("latin-1") + b" /Length %d >>\nstream\n" % len(data)
                    + data + b"\nendstream")

        catalog = add(None)
        pages_id = add(None)
        # fonts
        font_ids = {}
        for f in self.fonts.order:
            if not f.used:
                continue
            font_ids[f.res] = self._embed_font(f, add, stream_obj)
        # images
        img_ids = {}
        for key in self.image_order:
            name, (info, data, filt, parms, smask, mask) = self.images[key]
            extra = ""
            if smask:
                sinfo, sdata = smask
                sid = add(stream_obj("/Type /XObject /Subtype /Image /Width %d /Height %d "
                                     "/ColorSpace /DeviceGray /BitsPerComponent %d /Filter /FlateDecode"
                                     % (sinfo["Width"], sinfo["Height"], sinfo["BitsPerComponent"]),
                                     sdata, compress=False))
                extra += " /SMask %d 0 R" % sid
            if mask:
                extra += " /Mask %s" % mask
            d = "/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace %s /BitsPerComponent %d /Filter %s" % (
                info["Width"], info["Height"], info["ColorSpace"], info["BitsPerComponent"], filt)
            if parms:
                d += " /DecodeParms " + parms
            if "Decode" in info:
                d += " /Decode " + info["Decode"]
            img_ids[name] = add(stream_obj(d + extra, data, compress=False))
        if getattr(self, "_wm", None) is not None:
            # watermark: one form XObject (vector outlines) shared by all pages
            img_ids["WM"] = add(stream_obj("/Type /XObject /Subtype /Form /BBox [0 0 %s %s]" % (
                _fmt(self.pw), _fmt(self.ph)), self._wm))
        res = "<< /ProcSet [/PDF /Text /ImageB /ImageC /ImageI]"
        if font_ids:
            res += " /Font << %s >>" % " ".join("/%s %d 0 R" % (k, v) for k, v in font_ids.items())
        if img_ids:
            res += " /XObject << %s >>" % " ".join("/%s %d 0 R" % (k, v) for k, v in img_ids.items())
        res += " >>"
        res_id = add(res.encode("latin-1"))
        kids = []
        for s in page_streams:
            cid = add(stream_obj("", s))
            pid = add(("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %s %s] /Resources %d 0 R /Contents %d 0 R >>"
                       % (pages_id, _fmt(self.pw), _fmt(self.ph), res_id, cid)).encode("latin-1"))
            kids.append(pid)
        objs[pages_id - 1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (
            " ".join("%d 0 R" % k for k in kids), len(kids))).encode("latin-1")
        objs[catalog - 1] = ("<< /Type /Catalog /Pages %d 0 R%s >>" % (
            pages_id, " /ViewerPreferences << /Direction /R2L >>" if self.rtl else "")).encode("latin-1")
        info_id = add(b"<< /Producer (nmdp_docs pdf renderer) /Creator (nmdp_docs) >>")

        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, body in enumerate(objs, 1):
            offsets.append(len(out))
            out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
        xref = len(out)
        out += b"xref\n0 %d\n" % (len(objs) + 1)
        out += b"0000000000 65535 f \n"
        for o in offsets:
            out += b"%010d 00000 n \n" % o
        fid = hashlib.md5(bytes(out)).hexdigest().encode("ascii")
        out += (b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R /ID [<%s> <%s>] >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objs) + 1, catalog, info_id, fid, fid, xref))
        return bytes(out)

    def _embed_font(self, f, add, stream_obj):
        ttf = f.ttf
        gids = sorted(f.used)
        tag = "".join(chr(65 + (b % 26)) for b in hashlib.md5(
            (ttf.ps_name + ",".join(map(str, gids))).encode("ascii")).digest()[:6])
        base = "%s+%s" % (tag, ttf.ps_name)
        sub = ttf.subset(gids)
        ff = add(stream_obj("/Length1 %d" % len(sub), sub))
        sc = f.scale
        bbox = " ".join(_fmt(round(v * sc)) for v in ttf.bbox)
        flags = 4 | (1 if ttf.is_fixed_pitch else 0)
        fd = add(("<< /Type /FontDescriptor /FontName /%s /Flags %d /FontBBox [%s] /ItalicAngle %s "
                  "/Ascent %d /Descent %d /CapHeight %d /StemV %d /FontFile2 %d 0 R >>" % (
                      base, flags, bbox, _fmt(ttf.italic_angle), round(ttf.ascent * sc),
                      round(ttf.descent * sc), round((ttf.cap_height or ttf.ascent * 0.7) * sc),
                      120 if ttf.weight >= 600 else 80, ff)).encode("latin-1"))
        # W array: consecutive runs
        w_parts = []
        run_start = None
        run = []
        prev = None
        for g in gids:
            adv = ttf.advance(g) * sc
            if prev is not None and g == prev + 1:
                run.append(adv)
            else:
                if run:
                    w_parts.append("%d [%s]" % (run_start, " ".join(_fmt(round(v, 2)) for v in run)))
                run_start = g
                run = [adv]
            prev = g
        if run:
            w_parts.append("%d [%s]" % (run_start, " ".join(_fmt(round(v, 2)) for v in run)))
        cid = add(("<< /Type /Font /Subtype /CIDFontType2 /BaseFont /%s /CIDSystemInfo << /Registry (Adobe) "
                   "/Ordering (Identity) /Supplement 0 >> /FontDescriptor %d 0 R /DW %d /W [%s] "
                   "/CIDToGIDMap /Identity >>" % (base, fd, round(ttf.advance(0) * sc), " ".join(w_parts), )
                   ).encode("latin-1"))
        tu = add(stream_obj("", _tounicode(f.used)))
        return add(("<< /Type /Font /Subtype /Type0 /BaseFont /%s /Encoding /Identity-H "
                    "/DescendantFonts [%d 0 R] /ToUnicode %d 0 R >>" % (base, cid, tu)).encode("latin-1"))


def _utf16hex(s):
    out = []
    for ch in s:
        cp = ord(ch)
        if cp > 0xFFFF:
            cp -= 0x10000
            out.append("%04X%04X" % (0xD800 + (cp >> 10), 0xDC00 + (cp & 0x3FF)))
        else:
            out.append("%04X" % cp)
    return "".join(out)


def _tounicode(used):
    entries = [(g, t) for g, t in sorted(used.items()) if t and g]
    lines = [
        "/CIDInit /ProcSet findresource begin",
        "12 dict begin",
        "begincmap",
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def",
        "/CMapName /Adobe-Identity-UCS def",
        "/CMapType 2 def",
        "1 begincodespacerange",
        "<0000> <FFFF>",
        "endcodespacerange",
    ]
    for i in range(0, len(entries), 100):
        chunk = entries[i:i + 100]
        lines.append("%d beginbfchar" % len(chunk))
        for g, t in chunk:
            lines.append("<%04X> <%s>" % (g, _utf16hex(t)))
        lines.append("endbfchar")
    lines += ["endcmap", "CMapName currentdict /CMap defineresource pop", "end", "end"]
    return "\n".join(lines).encode("ascii")


def render_pdf(layout):
    """Render a layout dict (see LAYOUT.md) to PDF bytes."""
    return _Doc(layout).render()
