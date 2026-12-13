"""Read only the seven approved reference sheets from a local XLSX workbook."""
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET

# The source codes are internal identifiers, not registration numbers.
SPECS = {
    "products": ("المنتجات", ("كود الصنف", "اسم الصنف الأصلي", "الباركود", "كود مصدر التصنيع", "اسم المصنع / المصدر", "بلد المنشأ", "الشكل", "التركيز", "التعبئة", "الوحدة", "أكواد الشركات المرتبطة بالمصدر", "الشركات المرتبطة بالمصدر", "أكواد الموردين المباشرين", "الموردون المباشرون"), (0,), 1),
    "companies": ("الشركات", ("كود الشركة", "اسم الشركة / المورد الأصلي", "عدد مصادر التصنيع المرتبطة", "عدد الأصناف المرتبطة مباشرة"), (0,), 1),
    "suppliers": ("الموردون", ("كود المورد", "اسم المورد", "عدد الأصناف المرتبطة مباشرة", "عدد المصادر المرتبطة", "دليل الربط"), (0,), 1),
    "factories": ("المصانع", ("كود مصدر التصنيع", "اسم المصنع / المصدر الأصلي", "كود البلد", "بلد المنشأ", "عدد الأصناف", "أكواد الشركات المرتبطة", "أسماء الشركات المرتبطة"), (0,), 1),
    "company_factories": ("ربط الشركات بالمصانع", ("كود الشركة", "اسم الشركة", "كود مصدر التصنيع", "اسم المصنع / المصدر", "بلد المنشأ", "المصدر"), (0, 2), 1),
    "supplier_products": ("ربط الموردين بالمنتجات", ("كود الصنف", "اسم الصنف", "كود المورد", "اسم المورد", "كود المصنع / المصدر", "اسم المصنع / المصدر", "دليل العلاقة"), (0, 2), 1),
    "countries": ("الدول", ("كود البلد", "اسم البلد"), (0,), 1),
}

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"


def _text(element):
    return "".join(x.text or "" for x in element.iter(NS + "t"))


def _rows(root, shared, width):
    for row in root.iter(NS + "row"):
        out = [""] * width
        for cell in row.findall(NS + "c"):
            match = re.match(r"^([A-Z]+)[0-9]+$", cell.get("r", ""))
            if not match:
                raise ValueError("مرجع خلية غير صالح.")
            col = 0
            for letter in match.group(1):
                col = 26 * col + ord(letter) - 64
            if col > width:
                continue
            value = cell.findtext(NS + "v", "")
            if cell.get("t") == "s":
                value = shared[int(value)]
            elif cell.get("t") == "inlineStr":
                value = _text(cell)
            if cell.find(NS + "f") is not None:
                raise ValueError("يجب أن تكون بيانات الدليل قيمًا ثابتة وليست صيغًا.")
            out[col - 1] = value.strip()
        if any(out):
            yield out


def read_reference(file):
    with zipfile.ZipFile(file) as archive:
        if sum(i.file_size for i in archive.infolist()) > 120 * 1024 * 1024:
            raise ValueError("حجم البيانات المفكوكة يتجاوز الحد المسموح.")
        wb = ET.fromstring(archive.read("xl/workbook.xml"))
        relations = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        targets = {r.get("Id"): r.get("Target") for r in relations.findall(PKG + "Relationship") if r.get("TargetMode") != "External"}
        sheets = {}
        for sheet in wb.iter(NS + "sheet"):
            target = targets.get(sheet.get(REL + "id"), "")
            sheets[sheet.get("name")] = posixpath.normpath(target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target))
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = [_text(si) for si in ET.fromstring(archive.read("xl/sharedStrings.xml")).findall(NS + "si")]
        result = {}
        for category, (sheet, headers, keys, label) in SPECS.items():
            if sheet not in sheets:
                raise ValueError("ورقة مطلوبة غير موجودة: " + sheet)
            rows = iter(_rows(ET.fromstring(archive.read(sheets[sheet])), shared, len(headers)))
            if next(rows, None) != list(headers):
                raise ValueError("عناوين غير مطابقة في ورقة " + sheet)
            seen = set()
            records = []
            for values in rows:
                if any(not values[i] for i in keys) or not values[label]:
                    raise ValueError("كود أو اسم ناقص في " + sheet)
                code = "|".join(values[i] for i in keys)
                if code in seen or len(code) > 160 or len(values[label]) > 500:
                    raise ValueError("كود مكرر أو غير صالح في " + sheet)
                seen.add(code)
                records.append((code, values[label], values))
                if len(records) > 100000:
                    raise ValueError("عدد السجلات يتجاوز الحد.")
            result[category] = records
    if not result["products"]:
        raise ValueError("لا توجد أصناف في الملف.")
    ids = {key: {row[0] for row in rows} for key, rows in result.items()}
    for _, _, v in result["products"]:
        if v[3] not in ids["factories"]:
            raise ValueError("مرجع مصدر تصنيع غير موجود.")
    for _, _, v in result["company_factories"]:
        if v[0] not in ids["companies"] or v[2] not in ids["factories"]:
            raise ValueError("رابط شركة ومصدر تصنيع غير صالح.")
    for _, _, v in result["supplier_products"]:
        if v[0] not in ids["products"] or v[2] not in ids["suppliers"]:
            raise ValueError("رابط مورد وصنف غير صالح.")
    return result
