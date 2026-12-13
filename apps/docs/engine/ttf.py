"""Minimal TrueType reader and subsetter (standard library only).

Reads the tables a PDF renderer needs (head, hhea, maxp, hmtx, cmap,
OS/2, post, name, loca, glyf, GSUB) and writes a glyph subset that keeps
the original glyph ids (unused glyphs become empty), so a PDF can use
CIDToGIDMap /Identity with the subset font.
"""

import struct

__all__ = ["TTFont"]


def _u16(d, o):
    return struct.unpack_from(">H", d, o)[0]


def _i16(d, o):
    return struct.unpack_from(">h", d, o)[0]


def _u32(d, o):
    return struct.unpack_from(">I", d, o)[0]


def _checksum(data):
    if len(data) % 4:
        data = data + b"\0" * (4 - len(data) % 4)
    n = len(data) // 4
    return sum(struct.unpack(">%dI" % n, data)) & 0xFFFFFFFF


class TTFont(object):
    """A parsed TrueType (glyf-based) font."""

    def __init__(self, data, name=None):
        if isinstance(data, str):
            with open(data, "rb") as f:
                data = f.read()
        self.data = bytes(data)
        self.name = name
        self.tables = {}
        d = self.data
        tag = d[:4]
        if tag not in (b"\x00\x01\x00\x00", b"true"):
            raise ValueError("not a TrueType font (sfnt version %r)" % tag)
        num = _u16(d, 4)
        for i in range(num):
            rec = 12 + 16 * i
            t = d[rec:rec + 4].decode("latin-1")
            off = _u32(d, rec + 8)
            ln = _u32(d, rec + 12)
            self.tables[t] = (off, ln)
        for req in ("head", "hhea", "maxp", "hmtx", "cmap", "loca", "glyf"):
            if req not in self.tables:
                raise ValueError("font lacks required table %s" % req)
        self._parse_head()
        self._parse_hhea_maxp_hmtx()
        self._parse_os2_post()
        self._parse_name()
        self._parse_cmap()
        self._parse_loca()
        self._gsub = None

    # ------------------------------------------------------------ basic
    def table(self, tag):
        off, ln = self.tables[tag]
        return self.data[off:off + ln]

    def _parse_head(self):
        off = self.tables["head"][0]
        d = self.data
        self.units_per_em = _u16(d, off + 18)
        self.bbox = [_i16(d, off + 36 + 2 * i) for i in range(4)]
        self.index_to_loc_format = _i16(d, off + 50)

    def _parse_hhea_maxp_hmtx(self):
        d = self.data
        off = self.tables["hhea"][0]
        self.ascent = _i16(d, off + 4)
        self.descent = _i16(d, off + 6)
        self.line_gap = _i16(d, off + 8)
        n_hm = _u16(d, off + 34)
        self.num_glyphs = _u16(d, self.tables["maxp"][0] + 4)
        off = self.tables["hmtx"][0]
        adv = list(struct.unpack_from(">" + "Hh" * n_hm, d, off)[0::2])
        last = adv[-1] if adv else 0
        adv.extend([last] * (self.num_glyphs - n_hm))
        self.advances = adv

    def _parse_os2_post(self):
        d = self.data
        self.cap_height = int(self.ascent * 0.7)
        self.weight = 400
        self.typo_ascender = self.ascent
        self.typo_descender = self.descent
        self.win_ascent = self.ascent
        self.win_descent = -self.descent
        if "OS/2" in self.tables:
            off, ln = self.tables["OS/2"]
            self.weight = _u16(d, off + 4)
            self.typo_ascender = _i16(d, off + 68)
            self.typo_descender = _i16(d, off + 70)
            self.win_ascent = _u16(d, off + 74)
            self.win_descent = _u16(d, off + 76)
            version = _u16(d, off)
            if version >= 2 and ln >= 90:
                self.cap_height = _i16(d, off + 88)
        self.italic_angle = 0.0
        self.is_fixed_pitch = False
        if "post" in self.tables:
            off = self.tables["post"][0]
            ia = struct.unpack_from(">i", d, off + 4)[0]
            self.italic_angle = ia / 65536.0
            self.is_fixed_pitch = _u32(d, off + 12) != 0

    def _parse_name(self):
        self.ps_name = None
        self.family_name = None
        if "name" not in self.tables:
            return
        d = self.data
        off = self.tables["name"][0]
        count = _u16(d, off + 2)
        str_off = off + _u16(d, off + 4)
        found = {}
        for i in range(count):
            r = off + 6 + 12 * i
            pid, eid, lid, nid, ln, so = struct.unpack_from(">6H", d, r)
            if nid not in (1, 6):
                continue
            raw = d[str_off + so:str_off + so + ln]
            if pid == 3 or pid == 0:
                s = raw.decode("utf-16-be", "replace")
            else:
                s = raw.decode("latin-1")
            if nid not in found or pid == 3:
                found[nid] = s
        self.family_name = found.get(1)
        ps = found.get(6) or (self.family_name or "Font").replace(" ", "")
        self.ps_name = "".join(c for c in ps if 33 <= ord(c) < 127 and c not in "[](){}<>/%#")

    def _parse_cmap(self):
        d = self.data
        base = self.tables["cmap"][0]
        n = _u16(d, base + 2)
        subtables = []
        for i in range(n):
            pid, eid, off = struct.unpack_from(">HHI", d, base + 4 + 8 * i)
            fmt = _u16(d, base + off)
            subtables.append((pid, eid, fmt, base + off))
        cmap = {}
        # Prefer format 4 (BMP) then overlay format 12 (full repertoire).
        order = sorted(subtables, key=lambda s: (s[2] == 12, s[0] == 3))
        for pid, eid, fmt, off in order:
            if not (pid == 0 or (pid == 3 and eid in (1, 10))):
                continue
            if fmt == 4:
                cmap.update(self._cmap4(off))
            elif fmt == 12:
                cmap.update(self._cmap12(off))
        self.cmap = cmap

    def _cmap4(self, off):
        d = self.data
        segx2 = _u16(d, off + 6)
        seg = segx2 // 2
        ends = struct.unpack_from(">%dH" % seg, d, off + 14)
        starts = struct.unpack_from(">%dH" % seg, d, off + 16 + segx2)
        deltas = struct.unpack_from(">%dh" % seg, d, off + 16 + 2 * segx2)
        ro_pos = off + 16 + 3 * segx2
        ranges = struct.unpack_from(">%dH" % seg, d, ro_pos)
        out = {}
        for i in range(seg):
            s, e, dl, ro = starts[i], ends[i], deltas[i], ranges[i]
            if s == 0xFFFF:
                continue
            for c in range(s, e + 1):
                if ro == 0:
                    g = (c + dl) & 0xFFFF
                else:
                    p = ro_pos + 2 * i + ro + 2 * (c - s)
                    g = _u16(d, p)
                    if g:
                        g = (g + dl) & 0xFFFF
                if g:
                    out[c] = g
        return out

    def _cmap12(self, off):
        d = self.data
        ngroups = _u32(d, off + 12)
        out = {}
        for i in range(ngroups):
            s, e, g = struct.unpack_from(">III", d, off + 16 + 12 * i)
            for c in range(s, e + 1):
                out[c] = g + (c - s)
        return out

    def _parse_loca(self):
        d = self.data
        off = self.tables["loca"][0]
        n = self.num_glyphs + 1
        if self.index_to_loc_format == 0:
            self.loca = [2 * v for v in struct.unpack_from(">%dH" % n, d, off)]
        else:
            self.loca = list(struct.unpack_from(">%dI" % n, d, off))

    # ------------------------------------------------------------ queries
    def glyph_id(self, cp):
        return self.cmap.get(cp, 0)

    def has_char(self, cp):
        return cp in self.cmap

    def advance(self, gid):
        if 0 <= gid < self.num_glyphs:
            return self.advances[gid]
        return 0

    def glyph_data(self, gid):
        goff = self.tables["glyf"][0]
        a, b = self.loca[gid], self.loca[gid + 1]
        return self.data[goff + a:goff + b]

    def glyph_bbox(self, gid):
        """(xMin, yMin, xMax, yMax) in font units, or None for empty glyphs."""
        g = self.glyph_data(gid)
        if len(g) < 10:
            return None
        return struct.unpack_from(">hhhh", g, 2)

    def glyph_contours(self, gid, depth=0):
        """Outline of a glyph as a list of contours; each contour is a list of
        (x, y, on_curve) points in font units. Composite glyphs are resolved
        (x/y offsets and scale; point-matching is ignored)."""
        g = self.glyph_data(gid)
        if len(g) < 10 or depth > 8:
            return []
        nc = _i16(g, 0)
        if nc >= 0:
            ends = struct.unpack_from(">%dH" % nc, g, 10)
            npts = (ends[-1] + 1) if nc else 0
            p = 10 + 2 * nc
            ilen = _u16(g, p)
            p += 2 + ilen
            flags = []
            while len(flags) < npts:
                f = g[p]
                p += 1
                flags.append(f)
                if f & 8:
                    r = g[p]
                    p += 1
                    flags.extend([f] * r)
            flags = flags[:npts]
            xs = []
            v = 0
            for f in flags:
                if f & 2:
                    d = g[p]
                    p += 1
                    v += d if f & 16 else -d
                elif not f & 16:
                    v += _i16(g, p)
                    p += 2
                xs.append(v)
            ys = []
            v = 0
            for f in flags:
                if f & 4:
                    d = g[p]
                    p += 1
                    v += d if f & 32 else -d
                elif not f & 32:
                    v += _i16(g, p)
                    p += 2
                ys.append(v)
            contours = []
            start = 0
            for e in ends:
                contours.append([(xs[i], ys[i], bool(flags[i] & 1)) for i in range(start, e + 1)])
                start = e + 1
            return contours
        contours = []
        p = 10
        while True:
            flags = _u16(g, p)
            comp = _u16(g, p + 2)
            p += 4
            if flags & 1:
                a1, a2 = struct.unpack_from(">hh", g, p)
                p += 4
            else:
                a1, a2 = struct.unpack_from(">bb", g, p)
                p += 2
            xx, xy, yx, yy = 1.0, 0.0, 0.0, 1.0
            if flags & 0x0008:
                xx = yy = _i16(g, p) / 16384.0
                p += 2
            elif flags & 0x0040:
                xx = _i16(g, p) / 16384.0
                yy = _i16(g, p + 2) / 16384.0
                p += 4
            elif flags & 0x0080:
                xx, xy, yx, yy = [_i16(g, p + 2 * k) / 16384.0 for k in range(4)]
                p += 8
            dx, dy = (a1, a2) if flags & 2 else (0, 0)
            for c in self.glyph_contours(comp, depth + 1):
                contours.append([(x * xx + y * yx + dx, x * xy + y * yy + dy, on) for x, y, on in c])
            if not flags & 0x0020:
                break
        return contours

    def composite_components(self, gid):
        g = self.glyph_data(gid)
        if len(g) < 10 or _i16(g, 0) >= 0:
            return []
        comps = []
        p = 10
        while True:
            flags = _u16(g, p)
            comps.append(_u16(g, p + 2))
            p += 4
            p += 4 if flags & 0x0001 else 2
            if flags & 0x0008:
                p += 2
            elif flags & 0x0040:
                p += 4
            elif flags & 0x0080:
                p += 8
            if not flags & 0x0020:
                break
        return comps

    # ------------------------------------------------------------ subset
    def subset(self, gids):
        """Return font bytes containing only `gids` (+ components, + .notdef).

        Glyph ids are preserved, unused glyph slots are empty.
        """
        keep = set(g for g in gids if 0 <= g < self.num_glyphs)
        keep.add(0)
        stack = list(keep)
        while stack:
            g = stack.pop()
            for c in self.composite_components(g):
                if c not in keep and c < self.num_glyphs:
                    keep.add(c)
                    stack.append(c)
        glyf = bytearray()
        loca = []
        for g in range(self.num_glyphs):
            loca.append(len(glyf))
            if g in keep:
                gd = self.glyph_data(g)
                glyf += gd
                if len(glyf) % 4:
                    glyf += b"\0" * (4 - len(glyf) % 4)
        loca.append(len(glyf))
        loca_bytes = struct.pack(">%dI" % len(loca), *loca)
        head = bytearray(self.table("head"))
        struct.pack_into(">h", head, 50, 1)       # long loca
        struct.pack_into(">I", head, 8, 0)        # checkSumAdjustment
        out_tables = {
            "head": bytes(head),
            "hhea": self.table("hhea"),
            "maxp": self.table("maxp"),
            "hmtx": self.table("hmtx"),
            "loca": loca_bytes,
            "glyf": bytes(glyf),
        }
        for t in ("cvt ", "fpgm", "prep", "OS/2", "name", "post"):
            if t in self.tables:
                if t == "post":
                    # post format 3: no glyph names (much smaller)
                    p = bytearray(self.table("post")[:32])
                    struct.pack_into(">I", p, 0, 0x00030000)
                    out_tables[t] = bytes(p)
                else:
                    out_tables[t] = self.table(t)
        # minimal cmap (format 4, empty except the sentinel) so strict parsers are happy
        out_tables["cmap"] = struct.pack(">HHHHI", 0, 1, 3, 1, 12) + struct.pack(
            ">HHHHHHH", 4, 24, 0, 2, 2, 0, 0) + struct.pack(">HHhH", 0xFFFF, 0, 1, 0)
        return _build_sfnt(out_tables)

    # ------------------------------------------------------------ GSUB
    def gsub(self):
        """Lazily parsed GSUB: dict feature_tag -> list of lookup indices for
        script 'arab' (or DFLT), and the lookup list."""
        if self._gsub is None:
            self._gsub = _GSUB(self) if "GSUB" in self.tables else False
        return self._gsub or None


def _build_sfnt(tables):
    tags = sorted(tables)
    n = len(tags)
    es = 1
    while (1 << (es + 1)) <= n:
        es += 1
    sr = (1 << es) * 16
    header = struct.pack(">IHHHH", 0x00010000, n, sr, es, n * 16 - sr)
    offset = 12 + 16 * n
    directory = b""
    body = b""
    for t in tags:
        data = tables[t]
        directory += struct.pack(">4sIII", t.encode("latin-1"), _checksum(data), offset + len(body), len(data))
        body += data
        if len(data) % 4:
            body += b"\0" * (4 - len(data) % 4)
    font = bytearray(header + directory + body)
    total = _checksum(bytes(font))
    adj = (0xB1B0AFBA - total) & 0xFFFFFFFF
    # patch head.checkSumAdjustment
    hoff = 12 + 16 * tags.index("head")
    head_off = _u32(font, hoff + 8)
    struct.pack_into(">I", font, head_off + 8, adj)
    return bytes(font)


class _GSUB(object):
    """Subset of GSUB: single (1), ligature (4) and extension (7) lookups."""

    def __init__(self, font):
        d = font.data
        self.d = d
        self.base = font.tables["GSUB"][0]
        b = self.base
        script_off = b + _u16(d, b + 4)
        feat_off = b + _u16(d, b + 6)
        lookup_off = b + _u16(d, b + 8)
        # features
        nfeat = _u16(d, feat_off)
        self.feature_records = []
        for i in range(nfeat):
            tag = d[feat_off + 2 + 6 * i:feat_off + 6 + 6 * i].decode("latin-1")
            fo = feat_off + _u16(d, feat_off + 6 + 6 * i)
            cnt = _u16(d, fo + 2)
            lookups = list(struct.unpack_from(">%dH" % cnt, d, fo + 4))
            self.feature_records.append((tag, lookups))
        # scripts: choose 'arab' default langsys feature indices
        nscr = _u16(d, script_off)
        chosen = None
        scripts = {}
        for i in range(nscr):
            tag = d[script_off + 2 + 6 * i:script_off + 6 + 6 * i].decode("latin-1")
            so = script_off + _u16(d, script_off + 6 + 6 * i)
            scripts[tag] = so
        for want in ("arab", "DFLT", "latn"):
            if want in scripts:
                chosen = scripts[want]
                break
        feat_idx = set()
        if chosen is not None:
            dls = _u16(d, chosen)
            if dls:
                lo = chosen + dls
                req = _u16(d, lo + 2)
                cnt = _u16(d, lo + 4)
                feat_idx.update(struct.unpack_from(">%dH" % cnt, d, lo + 6))
                if req != 0xFFFF:
                    feat_idx.add(req)
        else:
            feat_idx = set(range(nfeat))
        self.features = {}
        for i in sorted(feat_idx):
            tag, lookups = self.feature_records[i]
            self.features.setdefault(tag, [])
            for l in lookups:
                if l not in self.features[tag]:
                    self.features[tag].append(l)
        # lookups
        nlook = _u16(d, lookup_off)
        self.lookup_offsets = [lookup_off + _u16(d, lookup_off + 2 + 2 * i) for i in range(nlook)]
        self._cache = {}

    def _coverage(self, off):
        d = self.d
        fmt = _u16(d, off)
        if fmt == 1:
            n = _u16(d, off + 2)
            return list(struct.unpack_from(">%dH" % n, d, off + 4))
        out = []
        n = _u16(d, off + 2)
        for i in range(n):
            s, e, si = struct.unpack_from(">HHH", d, off + 4 + 6 * i)
            out.extend(range(s, e + 1))
        return out

    def lookup(self, idx):
        """Return ('single', {gid: gid}) or ('lig', {first: [(comps, lig)]})
        or (None, None) for unsupported lookup types."""
        if idx in self._cache:
            return self._cache[idx]
        d = self.d
        lo = self.lookup_offsets[idx]
        ltype = _u16(d, lo)
        nsub = _u16(d, lo + 4)
        subs = [lo + _u16(d, lo + 6 + 2 * i) for i in range(nsub)]
        resolved = []
        for so in subs:
            t = ltype
            if t == 7:
                t = _u16(d, so + 2)
                so = so + _u32(d, so + 4)
            resolved.append((t, so))
        single = {}
        lig = {}
        kind = None
        for t, so in resolved:
            fmt = _u16(d, so)
            if t == 1:
                kind = "single"
                cov = self._coverage(so + _u16(d, so + 2))
                if fmt == 1:
                    delta = _i16(d, so + 4)
                    for g in cov:
                        single.setdefault(g, (g + delta) & 0xFFFF)
                else:
                    n = _u16(d, so + 4)
                    subst = struct.unpack_from(">%dH" % n, d, so + 6)
                    for g, s in zip(cov, subst):
                        single.setdefault(g, s)
            elif t == 4:
                kind = "lig"
                cov = self._coverage(so + _u16(d, so + 2))
                n = _u16(d, so + 4)
                for i, first in enumerate(cov[:n]):
                    lso = so + _u16(d, so + 6 + 2 * i)
                    nl = _u16(d, lso)
                    for j in range(nl):
                        lo2 = lso + _u16(d, lso + 2 + 2 * j)
                        lg = _u16(d, lo2)
                        cc = _u16(d, lo2 + 2)
                        comps = tuple(struct.unpack_from(">%dH" % (cc - 1), d, lo2 + 4)) if cc > 1 else ()
                        lig.setdefault(first, []).append((comps, lg))
        if kind == "single":
            res = ("single", single)
        elif kind == "lig":
            res = ("lig", lig)
        else:
            res = (None, None)
        self._cache[idx] = res
        return res

    def lookup_types(self, idx):
        d = self.d
        lo = self.lookup_offsets[idx]
        return _u16(d, lo)

    def single_map(self, feature):
        """Merged single-substitution map for a feature (first lookup wins)."""
        out = {}
        for li in self.features.get(feature, []):
            kind, m = self.lookup(li)
            if kind == "single":
                for k, v in m.items():
                    out.setdefault(k, v)
        return out

    def ligature_map(self, feature):
        out = {}
        for li in self.features.get(feature, []):
            kind, m = self.lookup(li)
            if kind == "lig":
                for k, v in m.items():
                    out.setdefault(k, []).extend(v)
        for k in out:
            out[k].sort(key=lambda e: -len(e[0]))
        return out
