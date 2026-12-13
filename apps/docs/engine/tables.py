"""Read the first worksheet of an .xlsx file, or a .csv file, into a list of rows of strings."""
import csv
import datetime
import io
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
M = "{%s}" % NS_MAIN

_BUILTIN_DATE_IDS = set(range(14, 23))
_CELL_REF = re.compile(r"^([A-Za-z]+)(\d*)$")


def _col_index(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _is_date_format(code):
    s = re.sub(r'"[^"]*"', "", code)          # quoted literals
    s = re.sub(r"\\.", "", s)                  # escaped chars
    s = re.sub(r"\[[^\]]*\]", "", s)           # [Red], [$-409], [h]
    s = s.split(";")[0].lower()
    if "d" in s or "y" in s:
        return True
    return "m" in s and "h" not in s and "s" not in s


def _rels(z, path):
    d, f = posixpath.split(path)
    name = posixpath.join(d, "_rels", f + ".rels")
    out = {}
    if name not in z.namelist():
        return out
    root = ET.fromstring(z.read(name))
    for r in root.iter("{%s}Relationship" % NS_PKG):
        target = r.get("Target", "")
        if r.get("TargetMode") == "External":
            continue
        if target.startswith("/"):
            full = target.lstrip("/")
        else:
            full = posixpath.normpath(posixpath.join(d, target))
        out[r.get("Id")] = (r.get("Type", ""), full)
    return out


def _text(el):
    """Text of a shared-string item / inline string (plain or rich-text runs)."""
    if el is None:
        return ""
    parts = []
    for child in el:
        if child.tag == M + "t":
            parts.append(child.text or "")
        elif child.tag == M + "r":
            t = child.find(M + "t")
            if t is not None:
                parts.append(t.text or "")
    return "".join(parts)


def _number(v):
    try:
        f = float(v)
    except ValueError:
        return v
    if f != f or f in (float("inf"), float("-inf")):
        return v
    if f.is_integer() and abs(f) < 1e16:
        return str(int(f))
    return "%.15g" % f


def _excel_date(v, date1904):
    try:
        f = float(v)
    except ValueError:
        return v
    base = datetime.datetime(1904, 1, 1) if date1904 else datetime.datetime(1899, 12, 30)
    try:
        return (base + datetime.timedelta(days=f)).date().isoformat()
    except OverflowError:
        return v


def _read_xlsx(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        wb_path = "xl/workbook.xml"
        for rid, (rtype, target) in _rels(z, "").items():
            if rtype.endswith("/officeDocument"):
                wb_path = target
        wb = ET.fromstring(z.read(wb_path))
        wb_rels = _rels(z, wb_path)
        date1904 = False
        pr = wb.find(M + "workbookPr")
        if pr is not None and pr.get("date1904") in ("1", "true"):
            date1904 = True
        sheets = wb.find(M + "sheets")
        first = sheets.find(M + "sheet") if sheets is not None else None
        if first is None:
            return []
        rid = first.get("{%s}id" % NS_REL)
        sheet_path = wb_rels.get(rid, ("", ""))[1]
        if sheet_path not in names:
            raise ValueError("first worksheet not found")

        shared = []
        styles_path = None
        for rtype, target in wb_rels.values():
            if rtype.endswith("/sharedStrings") and target in names:
                ss = ET.fromstring(z.read(target))
                shared = [_text(si) for si in ss.findall(M + "si")]
            elif rtype.endswith("/styles"):
                styles_path = target

        date_styles = set()
        if styles_path and styles_path in names:
            st = ET.fromstring(z.read(styles_path))
            custom = {}
            nf = st.find(M + "numFmts")
            if nf is not None:
                for f in nf.findall(M + "numFmt"):
                    custom[int(f.get("numFmtId", "0"))] = f.get("formatCode", "")
            xfs = st.find(M + "cellXfs")
            if xfs is not None:
                for i, xf in enumerate(xfs.findall(M + "xf")):
                    fid = int(xf.get("numFmtId", "0"))
                    if fid in _BUILTIN_DATE_IDS or (fid in custom and _is_date_format(custom[fid])):
                        date_styles.add(i)

        ws = ET.fromstring(z.read(sheet_path))

    rows = {}
    sd = ws.find(M + "sheetData")
    next_row = 0
    for row in (sd.findall(M + "row") if sd is not None else []):
        r = row.get("r")
        ri = int(r) - 1 if r and r.isdigit() else next_row
        next_row = ri + 1
        cells = {}
        next_col = 0
        for c in row.findall(M + "c"):
            ref = c.get("r")
            m = _CELL_REF.match(ref) if ref else None
            ci = _col_index(m.group(1)) if m else next_col
            next_col = ci + 1
            t = c.get("t", "n")
            v_el = c.find(M + "v")
            v = v_el.text if v_el is not None and v_el.text is not None else ""
            if t == "s":
                try:
                    val = shared[int(v)]
                except (ValueError, IndexError):
                    val = ""
            elif t == "inlineStr":
                val = _text(c.find(M + "is"))
            elif t == "b":
                val = "TRUE" if v.strip() in ("1", "true") else ("FALSE" if v != "" else "")
            elif t == "d":
                val = v[:10]
            elif t in ("str", "e"):
                val = v
            else:
                if v == "":
                    val = ""
                elif int(c.get("s", "0") or 0) in date_styles:
                    val = _excel_date(v, date1904)
                else:
                    val = _number(v)
            cells[ci] = val.strip()
        rows[ri] = cells
    return _grid(rows)


def _grid(rows):
    if not rows:
        return []
    width = 0
    for cells in rows.values():
        filled = [ci for ci, v in cells.items() if v != ""]
        if filled:
            width = max(width, max(filled) + 1)
    out = []
    for ri in range(max(rows) + 1):
        cells = rows.get(ri, {})
        out.append([cells.get(ci, "") for ci in range(width)])
    while out and not any(out[-1]):
        out.pop()
    return out


def _decode(data):
    for enc in ("utf-8-sig", "cp1256"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _sniff_delimiter(text):
    lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    best, best_score = ",", -1
    for d in (",", ";", "\t"):
        counts = []
        for ln in lines:
            # ignore delimiters inside double quotes
            counts.append(len(re.sub(r'"[^"]*"', "", ln).split(d)) - 1)
        if not counts or max(counts) == 0:
            continue
        common = max(set(counts), key=counts.count)
        score = counts.count(common) * 1000 + common
        if common > 0 and score > best_score:
            best, best_score = d, score
    return best


def _read_csv(data):
    text = _decode(data)
    delim = _sniff_delimiter(text)
    rows = [[cell.strip() for cell in row]
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=delim)]
    while rows and not any(rows[-1]):
        rows.pop()
    return rows


def read_table(data, filename):
    """Return the rows (lists of str) of an .xlsx (first worksheet) or .csv file."""
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")) or (data[:2] == b"PK" and not name.endswith(".csv")):
        return _read_xlsx(data)
    if name.endswith((".csv", ".txt", ".tsv")) or not name:
        return _read_csv(data)
    raise ValueError("unsupported file type: %s" % filename)
