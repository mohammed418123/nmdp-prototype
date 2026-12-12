"""Arabic shaping and a simplified bidi algorithm (standard library only).

shape(text)      -> list of Glyph-like items in logical order, each carrying
                    the source characters, the joining form and the Unicode
                    presentation-form code point to display.
bidi_levels(...) -> embedding level per character (simplified UAX #9 tuned
                    for official documents: Latin words, numbers, dates,
                    codes like TRN/2026/000001 and phone numbers like
                    +967 1 234567 keep their left-to-right order).
reorder(levels)  -> visual order (rule L2).
"""

import unicodedata

__all__ = [
    "joining_type", "shape", "ShapedChar", "bidi_classes", "bidi_levels",
    "reorder", "mirror", "is_arabic", "visual_string",
]

# ---------------------------------------------------------------- joining
# Joining types for U+0600..U+06FF (ArabicShaping.txt).  D = dual,
# R = right (joins only to the preceding letter), C = join causing
# (tatweel), U = non joining, T = transparent (marks).
_JT_RANGES = [
    (0x0600, 0x0605, "U"), (0x0608, 0x0608, "U"), (0x060B, 0x060B, "U"),
    (0x0610, 0x061A, "T"), (0x061C, 0x061C, "U"),
    (0x0620, 0x0620, "D"), (0x0621, 0x0621, "U"), (0x0622, 0x0625, "R"),
    (0x0626, 0x0626, "D"), (0x0627, 0x0627, "R"), (0x0628, 0x0628, "D"),
    (0x0629, 0x0629, "R"), (0x062A, 0x062E, "D"), (0x062F, 0x0632, "R"),
    (0x0633, 0x063F, "D"), (0x0640, 0x0640, "C"), (0x0641, 0x0647, "D"),
    (0x0648, 0x0648, "R"), (0x0649, 0x064A, "D"), (0x064B, 0x065F, "T"),
    (0x0660, 0x066D, "U"), (0x066E, 0x066F, "D"), (0x0670, 0x0670, "T"),
    (0x0671, 0x0673, "R"), (0x0674, 0x0674, "U"), (0x0675, 0x0677, "R"),
    (0x0678, 0x0687, "D"), (0x0688, 0x0699, "R"), (0x069A, 0x06BF, "D"),
    (0x06C0, 0x06C0, "R"), (0x06C1, 0x06C2, "D"), (0x06C3, 0x06CB, "R"),
    (0x06CC, 0x06CC, "D"), (0x06CD, 0x06CD, "R"), (0x06CE, 0x06CE, "D"),
    (0x06CF, 0x06CF, "R"), (0x06D0, 0x06D1, "D"), (0x06D2, 0x06D3, "R"),
    (0x06D4, 0x06D4, "U"), (0x06D5, 0x06D5, "R"), (0x06D6, 0x06DC, "T"),
    (0x06DD, 0x06DE, "U"), (0x06DF, 0x06E4, "T"), (0x06E5, 0x06E6, "U"),
    (0x06E7, 0x06E8, "T"), (0x06E9, 0x06E9, "U"), (0x06EA, 0x06ED, "T"),
    (0x06EE, 0x06EF, "R"), (0x06F0, 0x06F9, "U"), (0x06FA, 0x06FC, "D"),
    (0x06FD, 0x06FE, "U"), (0x06FF, 0x06FF, "D"),
]
_JT = {}
for _a, _b, _t in _JT_RANGES:
    for _c in range(_a, _b + 1):
        _JT[_c] = _t
_JT[0x200D] = "C"   # ZWJ
_JT[0x200C] = "U"   # ZWNJ


def joining_type(ch):
    cp = ord(ch)
    t = _JT.get(cp)
    if t is not None:
        return t
    cat = unicodedata.category(ch)
    if cat in ("Mn", "Me", "Cf"):
        return "T"
    return "U"


# ------------------------------------------------- presentation forms
# Built from the Unicode compatibility decompositions of the Arabic
# Presentation Forms blocks, e.g. U+FE8E = "<final> 0627".
_TAGS = {"<isolated>": "isol", "<final>": "fina", "<initial>": "init", "<medial>": "medi"}
_FORMS = {}       # base cp -> {form: presentation cp}
_LAMALEF = {}     # (lam, alef) -> {form: presentation cp}
_ALEFS = (0x0622, 0x0623, 0x0625, 0x0627)


def _build_forms():
    for lo, hi in ((0xFE70, 0xFEFF), (0xFB50, 0xFDFF)):
        for cp in range(lo, hi + 1):
            dec = unicodedata.decomposition(chr(cp))
            if not dec:
                continue
            parts = dec.split()
            form = _TAGS.get(parts[0])
            if form is None:
                continue
            bases = [int(p, 16) for p in parts[1:]]
            if len(bases) == 1:
                _FORMS.setdefault(bases[0], {}).setdefault(form, cp)
            elif len(bases) == 2 and bases[0] == 0x0644 and bases[1] in _ALEFS:
                _LAMALEF.setdefault(tuple(bases), {}).setdefault(form, cp)


_build_forms()


def presentation_form(cp, form):
    """Presentation-form code point of `cp` in `form`, or None."""
    return _FORMS.get(cp, {}).get(form)


class ShapedChar(object):
    """One shaped unit in logical order.

    text   : the source characters (1 char, or 2 for lam-alef)
    base   : tuple of base code points
    form   : 'isol' | 'init' | 'medi' | 'fina' | None (not Arabic joining)
    display: code point to look up in the font cmap (presentation form if
             one exists, else the base code point)
    start  : index of the first source character in the input string
    """
    __slots__ = ("text", "base", "form", "display", "start", "lig")

    def __init__(self, text, base, form, display, start, lig=False):
        self.text = text
        self.base = base
        self.form = form
        self.display = display
        self.start = start
        self.lig = lig

    def __repr__(self):
        return "ShapedChar(%r, %s, U+%04X)" % (self.text, self.form, self.display)


def _can_join_next(t):
    return t in ("D", "L", "C")


def _can_join_prev(t):
    return t in ("D", "R", "C")


def shape(text):
    """Contextual shaping of `text` (logical order). Returns [ShapedChar]."""
    n = len(text)
    types = [joining_type(c) for c in text]
    forms = [None] * n
    for i in range(n):
        t = types[i]
        if t in ("U", "T"):
            continue
        # previous / next non-transparent
        p = i - 1
        while p >= 0 and types[p] == "T":
            p -= 1
        q = i + 1
        while q < n and types[q] == "T":
            q += 1
        jp = p >= 0 and _can_join_prev(t) and _can_join_next(types[p])
        jn = q < n and _can_join_next(t) and _can_join_prev(types[q])
        if t == "C":
            forms[i] = None
            continue
        if jp and jn:
            f = "medi"
        elif jp:
            f = "fina"
        elif jn:
            f = "init"
        else:
            f = "isol"
        forms[i] = f
    out = []
    i = 0
    while i < n:
        c = text[i]
        cp = ord(c)
        # mandatory lam-alef ligature
        if cp == 0x0644 and i + 1 < n and ord(text[i + 1]) in _ALEFS:
            joined_prev = forms[i] in ("fina", "medi")
            lf = "fina" if joined_prev else "isol"
            pair = (cp, ord(text[i + 1]))
            disp = _LAMALEF.get(pair, {}).get(lf)
            if disp:
                out.append(ShapedChar(text[i:i + 2], pair, lf, disp, i, True))
                i += 2
                continue
        f = forms[i]
        disp = cp
        if f:
            pf = presentation_form(cp, f)
            if pf is None and f == "medi":
                # some letters lack a medial form: fall back sensibly
                pf = presentation_form(cp, "fina")
            if pf is None and f == "init":
                pf = presentation_form(cp, "isol")
            if pf is not None:
                disp = pf
        out.append(ShapedChar(c, (cp,), f, disp, i))
        i += 1
    return out


# ---------------------------------------------------------------- bidi
_MIRROR = {
    "(": ")", ")": "(", "[": "]", "]": "[", "{": "}", "}": "{",
    "<": ">", ">": "<", "«": "»", "»": "«",
    "‹": "›", "›": "‹", "≤": "≥", "≥": "≤",
}


def mirror(ch):
    return _MIRROR.get(ch, ch)


def is_arabic(ch):
    cp = ord(ch)
    return (0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F or 0x08A0 <= cp <= 0x08FF
            or 0xFB50 <= cp <= 0xFDFF or 0xFE70 <= cp <= 0xFEFF)


def bidi_classes(text):
    """Simplified classes: 'R' (right-to-left strong), 'L' (Latin letters),
    'E' (numbers, left-to-right inside), 'N' (neutral); marks, signs and
    number suffixes are resolved."""
    raw = []
    for ch in text:
        b = unicodedata.bidirectional(ch)
        if b in ("R", "AL"):
            raw.append("R")
        elif b == "L":
            raw.append("L")
        elif b in ("EN", "AN"):
            raw.append("E")
        elif b == "NSM":
            raw.append("M")
        elif b in ("ES", "ET"):
            raw.append("S")       # sign / unit: + - # $ % ...
        else:
            raw.append("N")       # WS, CS, ON, B, S, BN ...
    n = len(raw)
    cls = list(raw)
    # marks take the class of the preceding character
    for i in range(n):
        if cls[i] == "M":
            cls[i] = cls[i - 1] if i > 0 else "N"
    # signs touching a digit belong to the number (+967, 15%, -5)
    for i in range(n):
        if cls[i] == "S":
            nxt = cls[i + 1] if i + 1 < n else None
            prv = cls[i - 1] if i > 0 else None
            if nxt == "E" or prv == "E":
                cls[i] = "E"
            else:
                cls[i] = "N"
    return cls


_OPEN = {"(": ")", "[": "]", "{": "}", "\u00AB": "\u00BB"}
_CLOSE = dict((v, k) for k, v in _OPEN.items())


def _resolve_brackets(text, cls, para):
    """Rule N0 (simplified): a bracket pair takes the paragraph direction if
    it encloses text of that direction; if it encloses only text of the
    opposite direction it takes that direction when the text before the
    opening bracket has it too (numbers count as R, as in UAX #9)."""
    stack = []
    pairs = []
    for i, ch in enumerate(text):
        if cls[i] != "N":
            continue
        if ch in _OPEN:
            stack.append((ch, i))
        elif ch in _CLOSE:
            for k in range(len(stack) - 1, -1, -1):
                if stack[k][0] == _CLOSE[ch]:
                    pairs.append((stack[k][1], i))
                    del stack[k:]
                    break
    pairs.sort()
    for o, c in pairs:
        inner = set("L" if x == "E" else x for x in cls[o + 1:c])
        opp = "L" if para == "R" else "R"
        if para in inner:
            d = para
        elif opp in inner:
            prev = para
            for k in range(o - 1, -1, -1):
                if cls[k] in ("L", "R", "E"):
                    prev = "R" if cls[k] == "E" else cls[k]
                    break
            d = opp if prev == opp else para
        else:
            continue
        cls[o] = cls[c] = d


def bidi_levels(text, rtl=True):
    """Embedding level for every character of `text`."""
    para = "R" if rtl else "L"
    cls = bidi_classes(text)
    _resolve_brackets(text, cls, para)
    cls = ["L" if c == "E" else c for c in cls]
    n = len(cls)
    resolved = list(cls)
    i = 0
    while i < n:
        if cls[i] != "N":
            i += 1
            continue
        j = i
        while j < n and cls[j] == "N":
            j += 1
        prev = cls[i - 1] if i > 0 else para
        nxt = cls[j] if j < n else para
        d = prev if prev == nxt else para
        for k in range(i, j):
            resolved[k] = d
        i = j
    base = 1 if rtl else 0
    levels = []
    for d in resolved:
        if rtl:
            levels.append(1 if d == "R" else 2)
        else:
            levels.append(1 if d == "R" else 0)
    return levels


def reorder(levels):
    """Rule L2: return the visual order (list of logical indices)."""
    order = list(range(len(levels)))
    if not levels:
        return order
    hi = max(levels)
    lo_odd = min(l for l in levels)
    if lo_odd % 2 == 0:
        lo_odd += 1
    lev = list(levels)
    for level in range(hi, lo_odd - 1, -1):
        i = 0
        n = len(order)
        while i < n:
            if lev[i] >= level:
                j = i
                while j < n and lev[j] >= level:
                    j += 1
                order[i:j] = order[i:j][::-1]
                lev[i:j] = lev[i:j][::-1]
                i = j
            else:
                i += 1
    return order


def visual_string(text, rtl=True, shaped=False):
    """Convenience for tests/debugging: the line in visual (left-to-right)
    order, with mirrored brackets.  With shaped=True the Arabic letters are
    replaced by their presentation forms."""
    levels = bidi_levels(text, rtl)
    if shaped:
        units = shape(text)
        chars = [chr(u.display) for u in units]
        lv = [levels[u.start] for u in units]
    else:
        chars = list(text)
        lv = levels
    out = []
    for idx in reorder(lv):
        ch = chars[idx]
        if lv[idx] % 2:
            ch = mirror(ch)
        out.append(ch)
    return "".join(out)
