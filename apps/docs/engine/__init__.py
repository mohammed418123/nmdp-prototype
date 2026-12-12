"""nmdp_docs: DOCX/PDF document engine for the drug-authority system (standard library only)."""
from .png import qr_png, image_size
from .docx import render_docx
from .template import fill_docx_template, docx_placeholders
from .tables import read_table


def render_pdf(layout):
    """Render a layout to PDF bytes (implemented in .pdf, imported lazily)."""
    from .pdf import render_pdf as _r
    return _r(layout)


__all__ = ["render_docx", "render_pdf", "qr_png", "image_size", "fill_docx_template",
           "docx_placeholders", "read_table"]
