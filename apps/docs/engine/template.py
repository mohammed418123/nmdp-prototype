"""Fill {{placeholders}} in Word (.docx) templates uploaded by staff.

* placeholders split over several runs are merged per paragraph (the run where the
  placeholder starts keeps its formatting);
* dotted keys are looked up in nested dicts; missing keys become "";
* table rows containing {{item.*}} are repeated for every element of context["items"];
* bytes values (PNG/JPEG) become inline pictures.
"""
import io
import re
import zipfile
from xml.dom import minidom

from .ooxml import NS_W, NS_PKG_REL, NS_CT, REL_IMAGE, IMAGE_CT, inline_picture_xml, \
    picture_extent
from .png import image_kind

PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_ITEM_RE = re.compile(r"\{\{\s*item\.")
_PART_RE = re.compile(r"^word/(document|header\d*|footer\d*)\.xml$")
_SENT_OPEN, _SENT_CLOSE = "", ""
_SENT_RE = re.compile(_SENT_OPEN + r"(\d+)" + _SENT_CLOSE)
DEFAULT_IMAGE_MM = 25.0
_ARABIC = re.compile("[\u0600-\u06ff\u0750-\u077f\u08a0-\u08ff\ufb50-\ufdff\ufe70-\ufefc]")
_LTR_VALUE = re.compile("[0-9A-Za-z]")


def _parts(names):
    return sorted((n for n in names if _PART_RE.match(n)),
                  key=lambda n: (n != "word/document.xml", n))


def _is(node, local):
    return (node.nodeType == node.ELEMENT_NODE and node.namespaceURI == NS_W
            and node.localName == local)


def _elements(root, local):
    return list(root.getElementsByTagNameNS(NS_W, local))


def _ancestor(node, local):
    p = node.parentNode
    while p is not None and p.nodeType == p.ELEMENT_NODE:
        if _is(p, local):
            return p
        p = p.parentNode
    return None


def _text_of(t):
    return "".join(c.data for c in t.childNodes
                   if c.nodeType in (c.TEXT_NODE, c.CDATA_SECTION_NODE))


def _set_text(doc, t, text):
    while t.firstChild is not None:
        t.removeChild(t.firstChild)
    if text:
        t.appendChild(doc.createTextNode(text))
    t.setAttribute("xml:space", "preserve")


def _para_segments(p):
    """w:t elements of paragraph p (not of a nested paragraph), in document order."""
    return [t for t in _elements(p, "t") if _ancestor(t, "p") is p]


def _lookup(context, key):
    cur = context
    for part in key.split("."):
        if part == "":
            return None
        if isinstance(cur, dict):
            if part not in cur:
                return None
            cur = cur[part]
        elif isinstance(cur, (list, tuple)) and part.isdigit():
            i = int(part)
            if i >= len(cur):
                return None
            cur = cur[i]
        elif cur is not None and not part.startswith("_") and hasattr(cur, part):
            cur = getattr(cur, part)
        else:
            return None
    return cur


class _Filler:
    def __init__(self, zin, context):
        self.context = context if isinstance(context, dict) else {}
        self.files = {n: zin.read(n) for n in zin.namelist()}
        self.images = []
        self.pic_id = self._max_docpr_id() + 1
        sizes = self.context.get("_image_mm") or {}
        self.image_mm = sizes if isinstance(sizes, dict) else {}

    def _max_docpr_id(self):
        mx = 0
        for n, data in self.files.items():
            if n.endswith(".xml"):
                for m in re.finditer(rb'<wp:docPr\b[^>]*?\sid="(\d+)"', data):
                    mx = max(mx, int(m.group(1)))
        return mx

    # ----------------------------------------------------------- values
    def value(self, key, ctx):
        v = _lookup(ctx, key)
        if v is None:
            return ""
        if isinstance(v, (bytes, bytearray)):
            if image_kind(bytes(v)) is None:
                return ""
            self.images.append((bytes(v), key))
            return "%s%d%s" % (_SENT_OPEN, len(self.images) - 1, _SENT_CLOSE)
        return str(v)

    # ------------------------------------------------------- paragraphs
    def fill_paragraph(self, doc, p, ctx):
        segs = _para_segments(p)
        if not segs:
            return
        texts = [_text_of(t) for t in segs]
        full = "".join(texts)
        if "{{" not in full:
            return
        matches = list(PLACEHOLDER.finditer(full))
        if not matches:
            return
        rtl_para = bool(_ARABIC.search(full)) or bool(_elements(p, "bidi"))
        offsets, off = [], 0
        for tx in texts:
            offsets.append(off)
            off += len(tx)

        def seg_at(pos):
            for i, tx in enumerate(texts):
                if offsets[i] <= pos < offsets[i] + len(tx):
                    return i
            return len(texts) - 1

        # right-to-left so earlier offsets stay valid
        for m in reversed(matches):
            s, e = m.start(), m.end()
            repl = self.value(m.group(1).strip(), ctx)
            if rtl_para and _LTR_VALUE.search(repl) and not _ARABIC.search(repl) \
                    and _SENT_OPEN not in repl:
                # keep "2026-12-12" / "TRN/2026/1" left-to-right inside Arabic text
                repl = "\u200e" + repl + "\u200e"
            i, j = seg_at(s), seg_at(e - 1)
            oi, oj = offsets[i], offsets[j]
            if i == j:
                texts[i] = texts[i][:s - oi] + repl + texts[i][e - oi:]
            else:
                texts[i] = texts[i][:s - oi] + repl
                for k in range(i + 1, j):
                    texts[k] = ""
                texts[j] = texts[j][e - oj:]
        for t, tx in zip(segs, texts):
            _set_text(doc, t, tx)

    # ----------------------------------------------------------- tables
    def expand_rows(self, doc, root, ctx):
        items = ctx.get("items") or []
        if not isinstance(items, (list, tuple)):
            items = []
        for tr in _elements(root, "tr"):
            if tr.parentNode is None:
                continue
            row_text = "".join(_text_of(t) for t in _elements(tr, "t")
                               if _ancestor(t, "tr") is tr)
            if not _ITEM_RE.search(row_text):
                continue
            tbl = tr.parentNode
            siblings = [c for c in tbl.childNodes if _is(c, "tr")]
            pos = siblings.index(tr)
            row_ctx = dict(ctx)
            for idx, item in enumerate(items, 1):
                clone = tr.cloneNode(True)
                it = dict(item) if isinstance(item, dict) else {"value": item}
                it.setdefault("index", idx)
                row_ctx["item"] = it
                for p in _elements(clone, "p"):
                    self.fill_paragraph(doc, p, row_ctx)
                tbl.insertBefore(clone, tr)
            tbl.removeChild(tr)
            if pos > 0:
                self._mark_header(doc, siblings[0])

    def _mark_header(self, doc, first):
        trpr = None
        for c in first.childNodes:
            if _is(c, "trPr"):
                trpr = c
                break
        if trpr is None:
            trpr = doc.createElementNS(NS_W, "w:trPr")
            ref = None
            for c in first.childNodes:
                if c.nodeType == c.ELEMENT_NODE and not _is(c, "tblPrEx"):
                    ref = c
                    break
            first.insertBefore(trpr, ref)
        if not any(_is(c, "tblHeader") for c in trpr.childNodes):
            trpr.appendChild(doc.createElementNS(NS_W, "w:tblHeader"))

    # ----------------------------------------------------------- images
    def _add_image_rel(self, part, data):
        ext = "png" if image_kind(data) == "png" else "jpeg"
        n = 1
        while "word/media/tplimg%d.%s" % (n, ext) in self.files:
            n += 1
        media = "word/media/tplimg%d.%s" % (n, ext)
        self.files[media] = data
        d, f = part.rsplit("/", 1)
        rels_name = "%s/_rels/%s.rels" % (d, f)
        if rels_name in self.files:
            rdoc = minidom.parseString(self.files[rels_name])
        else:
            rdoc = minidom.parseString(('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                                        '<Relationships xmlns="%s"/>' % NS_PKG_REL).encode())
        root = rdoc.documentElement
        used = {e.getAttribute("Id") for e in root.getElementsByTagName("Relationship")}
        k = 1
        while "rId%d" % k in used:
            k += 1
        rid = "rId%d" % k
        rel = rdoc.createElementNS(NS_PKG_REL, "Relationship")
        rel.setAttribute("Id", rid)
        rel.setAttribute("Type", REL_IMAGE)
        rel.setAttribute("Target", media[len("word/"):])
        root.appendChild(rel)
        self.files[rels_name] = rdoc.toxml(encoding="UTF-8")
        self._ensure_default(ext)
        return rid

    def _ensure_default(self, ext):
        name = "[Content_Types].xml"
        cdoc = minidom.parseString(self.files[name])
        root = cdoc.documentElement
        for d in root.getElementsByTagName("Default"):
            if d.getAttribute("Extension").lower() == ext:
                return
        el = cdoc.createElementNS(NS_CT, "Default")
        el.setAttribute("Extension", ext)
        el.setAttribute("ContentType", IMAGE_CT[ext])
        root.insertBefore(el, root.firstChild)
        self.files[name] = cdoc.toxml(encoding="UTF-8")

    def place_images(self, doc, part):
        for t in _elements(doc.documentElement, "t"):
            text = _text_of(t)
            if _SENT_OPEN not in text:
                continue
            run = _ancestor(t, "r")
            if run is None or t.parentNode is not run:
                _set_text(doc, t, _SENT_RE.sub("", text))
                continue
            parent = run.parentNode
            rpr = next((c for c in run.childNodes if _is(c, "rPr")), None)
            pieces = _SENT_RE.split(text)   # text, id, text, id, ..., text
            for k, piece in enumerate(pieces):
                if k % 2 == 0:
                    if not piece:
                        continue
                    new = doc.createElementNS(NS_W, "w:r")
                    if rpr is not None:
                        new.appendChild(rpr.cloneNode(True))
                    nt = doc.createElementNS(NS_W, "w:t")
                    _set_text(doc, nt, piece)
                    new.appendChild(nt)
                else:
                    data, key = self.images[int(piece)]
                    try:
                        width = float(self.image_mm.get(key, DEFAULT_IMAGE_MM))
                    except (TypeError, ValueError):
                        width = DEFAULT_IMAGE_MM
                    cx, cy = picture_extent(data, width_mm=width)
                    rid = self._add_image_rel(part, data)
                    xml = inline_picture_xml(rid, cx, cy, self.pic_id,
                                             "Picture %d" % self.pic_id)
                    self.pic_id += 1
                    frag = minidom.parseString(
                        ('<w:r xmlns:w="%s">%s</w:r>' % (NS_W, xml)).encode("utf-8"))
                    new = doc.importNode(frag.documentElement, True)
                    if new.hasAttribute("xmlns:w"):
                        new.removeAttribute("xmlns:w")
                    if rpr is not None:
                        new.insertBefore(rpr.cloneNode(True), new.firstChild)
                parent.insertBefore(new, run)
            # keep any other content of the run (tabs, breaks) but drop this text
            run.removeChild(t)
            if not any(c.nodeType == c.ELEMENT_NODE and not _is(c, "rPr")
                       for c in run.childNodes):
                parent.removeChild(run)

    # ------------------------------------------------------------- main
    def process_part(self, part):
        doc = minidom.parseString(self.files[part])
        root = doc.documentElement
        self.images = []
        self.expand_rows(doc, root, self.context)
        for p in _elements(root, "p"):
            self.fill_paragraph(doc, p, self.context)
        if self.images:
            self.place_images(doc, part)
        self.files[part] = doc.toxml(encoding="UTF-8")

    def run(self):
        for part in _parts(self.files):
            self.process_part(part)
        buf = io.BytesIO()
        names = sorted(self.files, key=lambda n: n != "[Content_Types].xml")
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for n in names:
                z.writestr(n, self.files[n])
        return buf.getvalue()


def docx_placeholders(docx_bytes):
    """Distinct placeholder keys (e.g. 'authority.name') in document order."""
    seen = []
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        for part in _parts(z.namelist()):
            doc = minidom.parseString(z.read(part))
            for p in _elements(doc.documentElement, "p"):
                full = "".join(_text_of(t) for t in _para_segments(p))
                for m in PLACEHOLDER.finditer(full):
                    k = m.group(1).strip()
                    if k and k not in seen:
                        seen.append(k)
    return seen


def fill_docx_template(docx_bytes, context):
    """Return a copy of the .docx with every {{placeholder}} replaced from `context`."""
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as z:
        return _Filler(z, context or {}).run()
