import io
import zipfile

from django.contrib.auth.models import User
from django.test import Client

from apps.core.tests import DemoData

from .engine import docx_placeholders, fill_docx_template
from .models import DocType


class Documents(DemoData):
    def test_every_document_type_previews_in_pdf_and_word(self):
        c = Client()
        c.force_login(User.objects.get(username="admin"))
        self.assertEqual(DocType.objects.count(), 30)
        for dt in DocType.objects.all():
            pdf = c.get(f"/documents/types/{dt.pk}/preview.pdf")
            self.assertEqual(pdf.status_code, 200, dt.code)
            self.assertTrue(pdf.content.startswith(b"%PDF"), dt.code)
            docx = c.get(f"/documents/types/{dt.pk}/preview.docx")
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(docx.content)), dt.code)

    def test_word_template_round_trip(self):
        c = Client()
        c.force_login(User.objects.get(username="admin"))
        dt = DocType.objects.get(code="TRN")
        tpl = c.get(f"/documents/types/{dt.pk}/preview.word-template").content
        names = docx_placeholders(tpl)
        self.assertIn("document.number", names)
        filled = fill_docx_template(tpl, {"document": {"number": "TRN/1"}, "authority": {"name": "الهيئة"}, "items": []})
        self.assertNotIn(b"{{document.number}}", filled)
