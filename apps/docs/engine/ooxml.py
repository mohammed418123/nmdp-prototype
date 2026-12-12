"""Shared OOXML helpers (namespaces, escaping, units, inline picture XML)."""
import re

NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
NS_PIC = "http://schemas.openxmlformats.org/drawingml/2006/picture"
NS_V = "urn:schemas-microsoft-com:vml"
NS_O = "urn:schemas-microsoft-com:office:office"
NS_W10 = "urn:schemas-microsoft-com:office:word"
NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"

REL_IMAGE = NS_R + "/image"
REL_HEADER = NS_R + "/header"
REL_FOOTER = NS_R + "/footer"
REL_STYLES = NS_R + "/styles"
REL_SETTINGS = NS_R + "/settings"
REL_OFFICE_DOC = NS_R + "/officeDocument"
REL_CORE = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
REL_APP = NS_R + "/extended-properties"

IMAGE_CT = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg"}

EMU_PER_MM = 36000
TWIPS_PER_MM = 1440 / 25.4

# characters not allowed in XML 1.0
_BAD_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


def esc(text):
    """Escape text for XML element content / attribute values."""
    s = _BAD_XML.sub("", str(text))
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def mm_to_twips(mm):
    return int(round(float(mm) * TWIPS_PER_MM))


def mm_to_emu(mm):
    return int(round(float(mm) * EMU_PER_MM))


def inline_picture_xml(rid, cx, cy, pic_id, name):
    """A complete <w:drawing> element (inline picture); declares its own namespaces
    so it can be dropped into any part."""
    return (
        '<w:drawing><wp:inline xmlns:wp="%s" distT="0" distB="0" distL="0" distR="0">'
        '<wp:extent cx="%d" cy="%d"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
        '<wp:docPr id="%d" name="%s"/>'
        '<wp:cNvGraphicFramePr><a:graphicFrameLocks xmlns:a="%s" noChangeAspect="1"/>'
        '</wp:cNvGraphicFramePr>'
        '<a:graphic xmlns:a="%s"><a:graphicData uri="%s">'
        '<pic:pic xmlns:pic="%s"><pic:nvPicPr><pic:cNvPr id="0" name="%s"/><pic:cNvPicPr/>'
        '</pic:nvPicPr><pic:blipFill><a:blip xmlns:r="%s" r:embed="%s"/>'
        '<a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="%d" cy="%d"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
        '</a:graphicData></a:graphic></wp:inline></w:drawing>'
    ) % (NS_WP, cx, cy, pic_id, esc(name), NS_A, NS_A, NS_PIC, NS_PIC, esc(name),
         NS_R, esc(rid), cx, cy)


def picture_extent(data, width_mm=None, height_mm=None, default_width_mm=None):
    """Return (cx, cy) EMU for an image, keeping the aspect ratio when one side is missing."""
    from .png import image_size
    try:
        wpx, hpx = image_size(data)
    except ValueError:
        wpx, hpx = 100, 100
    wpx = max(wpx, 1)
    hpx = max(hpx, 1)
    if width_mm is None and height_mm is None:
        if default_width_mm is not None:
            width_mm = default_width_mm
        else:
            width_mm = wpx * 25.4 / 96.0
    if width_mm is not None and height_mm is None:
        height_mm = float(width_mm) * hpx / wpx
    elif height_mm is not None and width_mm is None:
        width_mm = float(height_mm) * wpx / hpx
    return mm_to_emu(width_mm), mm_to_emu(height_mm)
