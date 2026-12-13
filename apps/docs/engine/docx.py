"""Render a layout dict (see LAYOUT.md) to an editable, right-to-left aware .docx file."""
import datetime
import io
import re
import zipfile

from .ooxml import (
    NS_W, NS_R, NS_WP, NS_A, NS_PIC, NS_V, NS_O, NS_W10, NS_PKG_REL, NS_CT,
    REL_IMAGE, REL_HEADER, REL_FOOTER, REL_STYLES, REL_SETTINGS, REL_OFFICE_DOC,
    REL_CORE, REL_APP, IMAGE_CT, esc, mm_to_twips, inline_picture_xml, picture_extent,
)
from .png import image_kind

PAGE_SIZES_MM = {"A4": (210.0, 297.0), "A5": (148.0, 210.0), "LETTER": (215.9, 279.4)}

_ROOT_NS = ('xmlns:w="%s" xmlns:r="%s" xmlns:wp="%s" xmlns:a="%s" xmlns:pic="%s" '
            'xmlns:v="%s" xmlns:o="%s" xmlns:w10="%s"'
            % (NS_W, NS_R, NS_WP, NS_A, NS_PIC, NS_V, NS_O, NS_W10))
_XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

# Arabic script ranges (letters, presentation forms, Arabic-Indic digits)
_ARABIC = re.compile("[֐-ࣿיִ-﷿ﹰ-ﻼ]")
# Latin/digit segments that should stay as left-to-right runs
_LTR_SEG = re.compile(r"[A-Za-z0-9À-ɏ](?:[A-Za-z0-9À-ɏ .,/:_%+#\-]*"
                      r"[A-Za-z0-9À-ɏ%])?")

_LATIN = re.compile("[A-Za-z\u00c0-\u024f]")

CELL_MAR_LR = 80   # twips
CELL_MAR_TB = 30


def _hex(color, default=None):
    if not color:
        return default
    c = str(color).lstrip("#").upper()
    if re.fullmatch(r"[0-9A-F]{6}", c):
        return c
    return default


def _tint(color, amount):
    """Mix a hex colour with white (amount 0..1 of white)."""
    r, g, b = int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)
    r, g, b = (int(round(x + (255 - x) * amount)) for x in (r, g, b))
    return "%02X%02X%02X" % (r, g, b)


def _split(total, weights, n):
    weights = list(weights or [])[:n]
    weights += [1] * (n - len(weights))
    ws = []
    for w in weights:
        try:
            ws.append(max(float(w), 0.001))
        except (TypeError, ValueError):
            ws.append(1.0)
    s = sum(ws)
    raw = [total * w / s for w in ws]
    out = [int(x) for x in raw]
    rem = total - sum(out)
    for i in sorted(range(n), key=lambda i: raw[i] - out[i], reverse=True)[:rem]:
        out[i] += 1
    return out


class _Part:
    def __init__(self, name):
        self.name = name          # e.g. "document", "header1"
        self.rels = []            # (rid, type, target)

    def add_rel(self, rtype, target):
        rid = "rId%d" % (len(self.rels) + 1)
        self.rels.append((rid, rtype, target))
        return rid

    def rels_xml(self):
        out = [_XML_DECL, '<Relationships xmlns="%s">' % NS_PKG_REL]
        for rid, rtype, target in self.rels:
            out.append('<Relationship Id="%s" Type="%s" Target="%s"/>'
                       % (rid, rtype, esc(target)))
        out.append("</Relationships>")
        return "".join(out)


class _Renderer:
    def __init__(self, layout):
        layout = layout or {}
        self.layout = layout
        page = layout.get("page") or {}
        self.page = page
        size = str(page.get("size") or "A4").upper()
        w, h = PAGE_SIZES_MM.get(size, PAGE_SIZES_MM["A4"])
        self.landscape = bool(page.get("landscape"))
        if self.landscape:
            w, h = max(w, h), min(w, h)
        self.page_w_mm, self.page_h_mm = w, h
        m = list(page.get("margins_mm") or [15, 15, 15, 15]) + [15] * 4
        self.margins = [float(x) for x in m[:4]]  # top, right, bottom, left
        self.font = page.get("font") or "Noto Naskh Arabic"
        self.font_size = float(page.get("font_size") or 11)
        self.rtl = page.get("rtl", True) is not False
        self.accent = _hex(page.get("color"), "0B6E4F")
        self.label_fill = _tint(self.accent, 0.86)
        self.border_color = "7F7F7F"
        self.media = []           # (filename, bytes)
        self._pic_id = 0
        self._shape_id = 2048
        self.content_w = mm_to_twips(self.page_w_mm - self.margins[1] - self.margins[3])

    # ------------------------------------------------------------------ text
    def _jc(self, align):
        align = (align or "right").lower()
        if align in ("justify", "both"):
            return "both"
        if align == "center":
            return "center"
        if self.rtl:
            # In a bidi paragraph Word treats left/right as start/end (logical).
            return "left" if align == "right" else "right"
        return "left" if align == "left" else "right"

    def _rpr(self, size=None, bold=False, color=None, rtl=False, italic=False):
        hs = int(round(float(size or self.font_size) * 2))
        f = esc(self.font)
        out = ['<w:rPr><w:rFonts w:ascii="%s" w:hAnsi="%s" w:cs="%s" w:eastAsia="%s"/>'
               % (f, f, f, f)]
        if bold:
            out.append("<w:b/><w:bCs/>")
        if italic:
            out.append("<w:i/><w:iCs/>")
        c = _hex(color)
        if c:
            out.append('<w:color w:val="%s"/>' % c)
        out.append('<w:sz w:val="%d"/><w:szCs w:val="%d"/>' % (hs, hs))
        if rtl:
            out.append("<w:rtl/>")
        out.append("</w:rPr>")
        return "".join(out)

    def _segments(self, text):
        """Split a line into (segment, is_rtl) pieces: Latin/digit chunks LTR, the rest RTL."""
        if not self.rtl:
            return [(text, False)]
        if not _ARABIC.search(text):
            # a purely Latin line in a right-to-left paragraph: keep edge punctuation with
            # the Latin text (e.g. the final "." of an English sentence) using LRM marks
            if _LATIN.search(text) and text.strip():
                text = "\u200e" + text
                if not text.rstrip()[-1].isalnum():
                    text += "\u200e"
            return [(text, False)]
        out = []
        pos = 0
        for m in _LTR_SEG.finditer(text):
            if m.start() > pos:
                out.append((text[pos:m.start()], True))
            seg = m.group(0)
            if seg[0].isdigit() and _LATIN.search(seg):
                seg = "\u200e" + seg      # "500 mg" keeps its left-to-right order
            out.append((seg, False))
            pos = m.end()
        if pos < len(text):
            out.append((text[pos:], True))
        return out

    def runs(self, text, size=None, bold=False, color=None):
        if text is None:
            text = ""
        text = str(text).replace("\r\n", "\n").replace("\r", "\n")
        out = []
        for li, line in enumerate(text.split("\n")):
            if li:
                out.append("<w:r>%s<w:br/></w:r>" % self._rpr(size, bold, color))
            for seg, is_rtl in self._segments(line):
                if not seg:
                    continue
                out.append('<w:r>%s<w:t xml:space="preserve">%s</w:t></w:r>'
                           % (self._rpr(size, bold, color, is_rtl), esc(seg)))
        return "".join(out)

    def para(self, content="", align="right", before=0, after=0, keep_next=False,
             pbdr=None, ind=None, line=None, mark_size=None):
        ppr = ["<w:pPr>"]
        if keep_next:
            ppr.append("<w:keepNext/>")
        if pbdr:
            ppr.append("<w:pBdr>%s</w:pBdr>" % pbdr)
        if self.rtl:
            ppr.append("<w:bidi/>")
        if line:
            ppr.append('<w:spacing w:before="%d" w:after="%d" w:line="%d" w:lineRule="exact"/>'
                       % (before, after, line))
        else:
            ppr.append('<w:spacing w:before="%d" w:after="%d"/>' % (before, after))
        if ind:
            ppr.append('<w:ind w:left="%d" w:right="%d"/>' % ind)
        ppr.append('<w:jc w:val="%s"/>' % self._jc(align))
        if mark_size is not None:
            ppr.append(self._rpr(mark_size))
        ppr.append("</w:pPr>")
        return "<w:p>%s%s</w:p>" % ("".join(ppr), content)

    def tiny_para(self):
        """Near-invisible paragraph (separates tables, ends table cells)."""
        return self.para("", line=40, mark_size=1)

    # ---------------------------------------------------------------- images
    def picture_run(self, data, part, width_mm=None, height_mm=None, max_w_tw=None):
        kind = image_kind(data)
        if kind is None:
            return ""
        cx, cy = picture_extent(data, width_mm, height_mm)
        if max_w_tw:
            max_cx = int(max_w_tw / 1440.0 * 914400)
            if cx > max_cx > 0:
                cy = int(cy * max_cx / cx)
                cx = max_cx
        ext = "png" if kind == "png" else "jpeg"
        name = "image%d.%s" % (len(self.media) + 1, ext)
        self.media.append((name, data))
        rid = part.add_rel(REL_IMAGE, "media/" + name)
        self._pic_id += 1
        return "<w:r>%s</w:r>" % inline_picture_xml(rid, cx, cy, self._pic_id,
                                                    "Picture %d" % self._pic_id)

    # ---------------------------------------------------------------- tables
    def table(self, col_widths, rows, borders=True, header_rows=0, repeat_header=False,
              cant_split=True, fixed=True):
        """rows: list of rows; each row a list of (content_xml, fill_hex_or_None)."""
        total = sum(col_widths)
        b = ('<w:%s w:val="single" w:sz="4" w:space="0" w:color="%s"/>' if borders
             else '<w:%s w:val="nil"/>')
        sides = ("top", "left", "bottom", "right", "insideH", "insideV")
        if borders:
            bxml = "".join(b % (s, self.border_color) for s in sides)
        else:
            bxml = "".join(b % s for s in sides)
        out = ["<w:tbl><w:tblPr>"]
        if self.rtl:
            out.append("<w:bidiVisual/>")
        out.append('<w:tblW w:w="%d" w:type="dxa"/>' % total)
        out.append('<w:jc w:val="center"/>')
        out.append("<w:tblBorders>%s</w:tblBorders>" % bxml)
        if fixed:
            out.append('<w:tblLayout w:type="fixed"/>')
        out.append('<w:tblCellMar><w:top w:w="%d" w:type="dxa"/><w:left w:w="%d" w:type="dxa"/>'
                   '<w:bottom w:w="%d" w:type="dxa"/><w:right w:w="%d" w:type="dxa"/>'
                   '</w:tblCellMar>' % (CELL_MAR_TB, CELL_MAR_LR, CELL_MAR_TB, CELL_MAR_LR))
        out.append('<w:tblLook w:val="0000" w:firstRow="0" w:lastRow="0" w:firstColumn="0" '
                   'w:lastColumn="0" w:noHBand="1" w:noVBand="1"/>')
        out.append("</w:tblPr><w:tblGrid>")
        for w in col_widths:
            out.append('<w:gridCol w:w="%d"/>' % w)
        out.append("</w:tblGrid>")
        for ri, row in enumerate(rows):
            trpr = []
            if cant_split:
                trpr.append("<w:cantSplit/>")
            if ri < header_rows and repeat_header:
                trpr.append("<w:tblHeader/>")
            out.append("<w:tr>")
            if trpr:
                out.append("<w:trPr>%s</w:trPr>" % "".join(trpr))
            for ci, cell in enumerate(row):
                content, fill = cell
                w = col_widths[ci] if ci < len(col_widths) else col_widths[-1]
                out.append('<w:tc><w:tcPr><w:tcW w:w="%d" w:type="dxa"/>' % w)
                if fill:
                    out.append('<w:shd w:val="clear" w:color="auto" w:fill="%s"/>' % fill)
                out.append('<w:vAlign w:val="center"/></w:tcPr>')
                if not content or content.rstrip().endswith("</w:tbl>"):
                    content = (content or "") + self.tiny_para() if content else self.para("")
                out.append(content)
                out.append("</w:tc>")
            out.append("</w:tr>")
        out.append("</w:tbl>")
        return "".join(out)

    # ---------------------------------------------------------------- blocks
    def blocks(self, blocks, width, part, in_cell=False):
        out = []
        for blk in blocks or []:
            if not isinstance(blk, dict):
                continue
            fn = getattr(self, "b_" + str(blk.get("type", "")).lower(), None)
            if fn is None:
                continue
            out.append(fn(blk, width, part, in_cell))
        return "".join(out)

    def b_heading(self, blk, width, part, in_cell):
        size = blk.get("size") or 16
        return self.para(self.runs(blk.get("text", ""), size, True, blk.get("color")),
                         blk.get("align") or "center", before=0 if in_cell else 60,
                         after=40 if in_cell else 100, keep_next=True, mark_size=size)

    def b_para(self, blk, width, part, in_cell):
        size = blk.get("size")
        return self.para(self.runs(blk.get("text", ""), size, bool(blk.get("bold")),
                                   blk.get("color")),
                         blk.get("align") or "right", after=0 if in_cell else 80,
                         mark_size=size)

    def b_spacer(self, blk, width, part, in_cell):
        mm = float(blk.get("mm", 4) or 0)
        tw = max(mm_to_twips(mm), 20)
        return self.para("", line=tw, mark_size=1)

    def b_rule(self, blk, width, part, in_cell):
        bdr = '<w:bottom w:val="single" w:sz="12" w:space="1" w:color="%s"/>' % self.accent
        return self.para("", before=40, after=80, pbdr=bdr, line=120, mark_size=2)

    def b_pagebreak(self, blk, width, part, in_cell):
        return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'

    def b_image(self, blk, width, part, in_cell):
        data = blk.get("data")
        if not isinstance(data, (bytes, bytearray)):
            return ""
        run = self.picture_run(bytes(data), part, blk.get("width_mm"), blk.get("height_mm"),
                               max_w_tw=width)
        return self.para(run, blk.get("align") or "center", after=0 if in_cell else 60)

    def b_kv(self, blk, width, part, in_cell):
        cols = max(int(blk.get("cols") or 2), 1)
        pairs = [list(r) + ["", ""] for r in (blk.get("rows") or [])]
        if not pairs:
            return ""
        size = blk.get("font_size")
        weights = blk.get("widths") or [2, 3] * cols
        col_w = _split(width, weights, cols * 2)
        rows = []
        for i in range(0, len(pairs), cols):
            chunk = pairs[i:i + cols]
            row = []
            for j in range(cols):
                if j < len(chunk):
                    label, value = chunk[j][0], chunk[j][1]
                    row.append((self.para(self.runs(label, size, True), "right",
                                          mark_size=size), self.label_fill))
                    row.append((self.para(self.runs(value, size), "right", mark_size=size),
                                None))
                else:
                    row.append((self.para("", mark_size=size), self.label_fill))
                    row.append((self.para("", mark_size=size), None))
            rows.append(row)
        return self.table(col_w, rows, borders=True) + self.tiny_para()

    def b_table(self, blk, width, part, in_cell):
        headers = [("" if h is None else h) for h in (blk.get("headers") or [])]
        body = blk.get("rows") or []
        n = max([len(headers)] + [len(r) for r in body] + [1])
        size = blk.get("font_size")
        aligns = list(blk.get("align") or [])
        aligns += ["right"] * (n - len(aligns))
        col_w = _split(width, blk.get("widths"), n)
        rows = []
        if headers:
            hdr = []
            for ci in range(n):
                txt = headers[ci] if ci < len(headers) else ""
                hdr.append((self.para(self.runs(txt, size, True, "FFFFFF"), "center",
                                      keep_next=True, mark_size=size), self.accent))
            rows.append(hdr)
        for r in body:
            row = []
            for ci in range(n):
                v = r[ci] if ci < len(r) else ""
                v = "" if v is None else v
                row.append((self.para(self.runs(v, size), aligns[ci], mark_size=size), None))
            rows.append(row)
        rep = blk.get("repeat_header", True) is not False
        return self.table(col_w, rows, borders=True, header_rows=1 if headers else 0,
                          repeat_header=rep) + self.tiny_para()

    def b_row(self, blk, width, part, in_cell):
        cells = blk.get("cells") or []
        if not cells:
            return ""
        col_w = _split(width, blk.get("widths"), len(cells))
        rows = [[(self.blocks(c, max(w - 2 * CELL_MAR_LR, 200), part, True), None)
                 for c, w in zip(cells, col_w)]]
        return self.table(col_w, rows, borders=bool(blk.get("border"))) + self.tiny_para()

    def b_signatures(self, blk, width, part, in_cell):
        items = blk.get("items") or []
        if not items:
            return ""
        col_w = _split(width, None, len(items))
        row = []
        for it, w in zip(items, col_w):
            it = it or {}
            ind = int(w * 0.12)
            line = '<w:bottom w:val="single" w:sz="6" w:space="1" w:color="404040"/>'
            content = (self.para(self.runs(it.get("title", ""), None, True), "center", after=0)
                       + self.para("", line=mm_to_twips(12), mark_size=1, pbdr=line,
                                   ind=(ind, ind))
                       + self.para(self.runs(it.get("name", "") or "", None), "center",
                                   before=60))
            row.append((content, None))
        return self.table(col_w, [row], borders=False) + self.tiny_para()

    # ----------------------------------------------------------- page parts
    def watermark_xml(self, text):
        self._shape_id += 1
        cw_pt = (self.page_w_mm - self.margins[1] - self.margins[3]) * 72 / 25.4
        ch_pt = (self.page_h_mm - self.margins[0] - self.margins[2]) * 72 / 25.4
        w_pt = min(cw_pt, ch_pt) * 1.05
        ratio = max(2.0, len(text) * 0.33)
        h_pt = w_pt / ratio
        shapetype = (
            '<v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" adj="10800" '
            'path="m@7,l@8,m@5,21600l@6,21600e"><v:formulas>'
            '<v:f eqn="sum #0 0 10800"/><v:f eqn="prod #0 2 1"/><v:f eqn="sum 21600 0 @1"/>'
            '<v:f eqn="sum 0 0 @2"/><v:f eqn="sum 21600 0 @3"/><v:f eqn="if @0 @3 0"/>'
            '<v:f eqn="if @0 21600 @1"/><v:f eqn="if @0 0 @2"/><v:f eqn="if @0 @4 21600"/>'
            '<v:f eqn="mid @5 @6"/><v:f eqn="mid @8 @5"/><v:f eqn="mid @7 @8"/>'
            '<v:f eqn="mid @6 @7"/><v:f eqn="sum @6 0 @5"/></v:formulas>'
            '<v:path textpathok="t" o:connecttype="custom" '
            'o:connectlocs="@9,0;@10,10800;@11,21600;@12,10800" '
            'o:connectangles="270,180,90,0"/><v:textpath on="t" fitshape="t"/>'
            '<v:handles><v:h position="#0,bottomRight" xrange="6629,14971"/></v:handles>'
            '<o:lock v:ext="edit" text="t" shapetype="t"/></v:shapetype>')
        shape = (
            '<v:shape id="PowerPlusWaterMarkObject%d" o:spid="_x0000_s%d" type="#_x0000_t136" '
            'style="position:absolute;margin-left:0;margin-top:0;width:%.2fpt;height:%.2fpt;'
            'rotation:315;z-index:-251657216;mso-position-horizontal:center;'
            'mso-position-horizontal-relative:margin;mso-position-vertical:center;'
            'mso-position-vertical-relative:margin" o:allowincell="f" fillcolor="#d0d0d0" '
            'stroked="f"><v:fill opacity=".5"/>'
            '<v:textpath style="font-family:&quot;%s&quot;;font-size:1pt" string="%s"/>'
            '<w10:wrap anchorx="margin" anchory="margin"/></v:shape>'
        ) % (self._shape_id - 2048, self._shape_id, w_pt, h_pt, esc(self.font), esc(text))
        return ('<w:p><w:pPr>%s<w:spacing w:before="0" w:after="0"/></w:pPr>'
                '<w:r><w:rPr><w:noProof/></w:rPr><w:pict>%s%s</w:pict></w:r></w:p>'
                % ("<w:bidi/>" if self.rtl else "", shapetype, shape))

    def page_number_xml(self):
        size = max(self.font_size - 2, 7)

        def field(instr):
            rpr = self._rpr(size)
            return ('<w:r>%s<w:fldChar w:fldCharType="begin"/></w:r>'
                    '<w:r>%s<w:instrText xml:space="preserve"> %s </w:instrText></w:r>'
                    '<w:r>%s<w:fldChar w:fldCharType="separate"/></w:r>'
                    '<w:r>%s<w:t>1</w:t></w:r>'
                    '<w:r>%s<w:fldChar w:fldCharType="end"/></w:r>'
                    % (rpr, rpr, instr, rpr, rpr, rpr))
        content = (self.runs("صفحة ", size) + field("PAGE") + self.runs(" من ", size)
                   + field("NUMPAGES"))
        return self.para(content, "center", before=40, mark_size=size)

    def hdr_ftr_xml(self, tag, inner):
        return '%s<w:%s %s>%s</w:%s>' % (_XML_DECL, tag, _ROOT_NS, inner or self.para(""), tag)

    # ---------------------------------------------------------------- build
    def render(self):
        doc_part = _Part("document")
        hdr_part = _Part("header1")
        ftr_part = _Part("footer1")

        body = self.blocks(self.layout.get("body"), self.content_w, doc_part)
        if not body:
            body = self.para("")

        header_inner = self.blocks(self.layout.get("header"), self.content_w, hdr_part)
        wm = self.page.get("watermark")
        if wm:
            header_inner += self.watermark_xml(str(wm))
        footer_inner = self.blocks(self.layout.get("footer"), self.content_w, ftr_part)
        if self.page.get("page_numbers", True):
            footer_inner += self.page_number_xml()

        doc_part.add_rel(REL_STYLES, "styles.xml")
        doc_part.add_rel(REL_SETTINGS, "settings.xml")
        hdr_rid = doc_part.add_rel(REL_HEADER, "header1.xml")
        ftr_rid = doc_part.add_rel(REL_FOOTER, "footer1.xml")

        pw, ph = mm_to_twips(self.page_w_mm), mm_to_twips(self.page_h_mm)
        top, right, bottom, left = (mm_to_twips(x) for x in self.margins)
        hdr_dist = mm_to_twips(min(8.0, self.margins[0] / 2.0))
        ftr_dist = mm_to_twips(min(8.0, self.margins[2] / 2.0))
        sect = ('<w:sectPr><w:headerReference w:type="default" r:id="%s"/>'
                '<w:footerReference w:type="default" r:id="%s"/>'
                '<w:pgSz w:w="%d" w:h="%d"%s/>'
                '<w:pgMar w:top="%d" w:right="%d" w:bottom="%d" w:left="%d" w:header="%d" '
                'w:footer="%d" w:gutter="0"/><w:cols w:space="708"/>%s'
                '<w:docGrid w:linePitch="360"/></w:sectPr>'
                % (hdr_rid, ftr_rid, pw, ph,
                   ' w:orient="landscape"' if self.landscape else "",
                   top, right, bottom, left, hdr_dist, ftr_dist,
                   "<w:bidi/>" if self.rtl else ""))
        document = '%s<w:document %s><w:body>%s%s</w:body></w:document>' % (
            _XML_DECL, _ROOT_NS, body, sect)

        files = {
            "[Content_Types].xml": self.content_types(),
            "_rels/.rels": self.root_rels(),
            "docProps/core.xml": self.core_xml(),
            "docProps/app.xml": self.app_xml(),
            "word/document.xml": document,
            "word/_rels/document.xml.rels": doc_part.rels_xml(),
            "word/styles.xml": self.styles_xml(),
            "word/settings.xml": self.settings_xml(),
            "word/header1.xml": self.hdr_ftr_xml("hdr", header_inner),
            "word/footer1.xml": self.hdr_ftr_xml("ftr", footer_inner),
        }
        if hdr_part.rels:
            files["word/_rels/header1.xml.rels"] = hdr_part.rels_xml()
        if ftr_part.rels:
            files["word/_rels/footer1.xml.rels"] = ftr_part.rels_xml()

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            order = ["[Content_Types].xml", "_rels/.rels"]
            for name in order + [n for n in files if n not in order]:
                z.writestr(name, files[name].encode("utf-8"))
            for name, data in self.media:
                z.writestr("word/media/" + name, data, compress_type=zipfile.ZIP_STORED)
        return buf.getvalue()

    def content_types(self):
        wml = "application/vnd.openxmlformats-officedocument.wordprocessingml"
        parts = [
            ("/word/document.xml", wml + ".document.main+xml"),
            ("/word/styles.xml", wml + ".styles+xml"),
            ("/word/settings.xml", wml + ".settings+xml"),
            ("/word/header1.xml", wml + ".header+xml"),
            ("/word/footer1.xml", wml + ".footer+xml"),
            ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
            ("/docProps/app.xml",
             "application/vnd.openxmlformats-officedocument.extended-properties+xml"),
        ]
        out = [_XML_DECL, '<Types xmlns="%s">' % NS_CT,
               '<Default Extension="rels" '
               'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
               '<Default Extension="xml" ContentType="application/xml"/>']
        for ext in ("png", "jpeg", "jpg"):
            out.append('<Default Extension="%s" ContentType="%s"/>' % (ext, IMAGE_CT[ext]))
        for name, ct in parts:
            out.append('<Override PartName="%s" ContentType="%s"/>' % (name, ct))
        out.append("</Types>")
        return "".join(out)

    def root_rels(self):
        return (_XML_DECL + '<Relationships xmlns="%s">'
                '<Relationship Id="rId1" Type="%s" Target="word/document.xml"/>'
                '<Relationship Id="rId2" Type="%s" Target="docProps/core.xml"/>'
                '<Relationship Id="rId3" Type="%s" Target="docProps/app.xml"/>'
                '</Relationships>' % (NS_PKG_REL, REL_OFFICE_DOC, REL_CORE, REL_APP))

    def core_xml(self):
        meta = self.layout.get("meta") or {}
        now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        return (_XML_DECL +
                '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/'
                'metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
                'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/'
                'dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
                '<dc:title>%s</dc:title><dc:creator>%s</dc:creator><dc:language>ar-YE</dc:language>'
                '<dcterms:created xsi:type="dcterms:W3CDTF">%s</dcterms:created>'
                '<dcterms:modified xsi:type="dcterms:W3CDTF">%s</dcterms:modified>'
                '</cp:coreProperties>'
                % (esc(meta.get("title", "")), esc(meta.get("author", "NMDP")), now, now))

    def app_xml(self):
        return (_XML_DECL +
                '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
                'extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/'
                '2006/docPropsVTypes"><Application>nmdp_docs</Application>'
                '<DocSecurity>0</DocSecurity><AppVersion>16.0000</AppVersion></Properties>')

    def styles_xml(self):
        f = esc(self.font)
        hs = int(round(self.font_size * 2))
        bidi = "<w:bidi/>" if self.rtl else ""
        jc = '<w:jc w:val="left"/>' if self.rtl else ""
        return (_XML_DECL + '<w:styles xmlns:w="%s">'
                '<w:docDefaults><w:rPrDefault><w:rPr>'
                '<w:rFonts w:ascii="%s" w:hAnsi="%s" w:cs="%s" w:eastAsia="%s"/>'
                '<w:sz w:val="%d"/><w:szCs w:val="%d"/>'
                '<w:lang w:val="en-US" w:eastAsia="en-US" w:bidi="ar-YE"/>'
                '</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
                '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>'
                '</w:pPrDefault></w:docDefaults>'
                '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
                '<w:qFormat/><w:pPr>%s<w:spacing w:after="0" w:line="240" w:lineRule="auto"/>%s'
                '</w:pPr><w:rPr><w:rFonts w:ascii="%s" w:hAnsi="%s" w:cs="%s" w:eastAsia="%s"/>'
                '<w:sz w:val="%d"/><w:szCs w:val="%d"/></w:rPr></w:style>'
                '<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont">'
                '<w:name w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/>'
                '</w:style>'
                '<w:style w:type="table" w:default="1" w:styleId="TableNormal">'
                '<w:name w:val="Normal Table"/><w:uiPriority w:val="99"/><w:semiHidden/>'
                '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar>'
                '<w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
                '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/>'
                '</w:tblCellMar></w:tblPr></w:style>'
                '<w:style w:type="numbering" w:default="1" w:styleId="NoList">'
                '<w:name w:val="No List"/><w:uiPriority w:val="99"/><w:semiHidden/></w:style>'
                '<w:style w:type="paragraph" w:styleId="Header"><w:name w:val="header"/>'
                '<w:basedOn w:val="Normal"/></w:style>'
                '<w:style w:type="paragraph" w:styleId="Footer"><w:name w:val="footer"/>'
                '<w:basedOn w:val="Normal"/></w:style>'
                '</w:styles>' % (NS_W, f, f, f, f, hs, hs, bidi, jc, f, f, f, f, hs, hs))

    def settings_xml(self):
        return (_XML_DECL + '<w:settings xmlns:w="%s"><w:zoom w:percent="100"/>'
                '<w:defaultTabStop w:val="720"/>'
                '<w:characterSpacingControl w:val="doNotCompress"/>'
                '<w:compat><w:compatSetting w:name="compatibilityMode" '
                'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>'
                '<w:themeFontLang w:val="en-US" w:bidi="ar-YE"/>'
                '</w:settings>' % NS_W)


def render_docx(layout):
    """Render a layout dict (see LAYOUT.md) to .docx bytes."""
    return _Renderer(layout).render()
