"""محرك المستندات الرسمية: أنواع المستندات، وقوالبها بإصداراتها، والمستندات الصادرة (لا تتغير بعد إصدارها)."""

import hashlib
import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

USER = settings.AUTH_USER_MODEL


class DocType(models.Model):
    code = models.CharField("الرمز", max_length=30, unique=True)
    name = models.CharField("نوع المستند", max_length=160)
    module = models.CharField("الوحدة", max_length=30, help_text="الوحدة التي تُمنح فيها صلاحية إصداره وطباعته")
    sequence = models.CharField("رمز تسلسل الأرقام", max_length=20, blank=True)
    builtin = models.CharField("التصميم المدمج", max_length=40, blank=True,
                               help_text="اسم التصميم المبني في النظام لهذا المستند، إن وجد")
    landscape = models.BooleanField("أفقي", default=False)
    fields_hint = models.TextField("الحقول المتاحة", blank=True)
    active = models.BooleanField("مفعّل", default=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "نوع مستند"

    def __str__(self):
        return self.name

    def current_template(self, on=None):
        on = on or timezone.localdate()
        return self.templates.filter(status=DocTemplate.Status.APPROVED, effective_from__lte=on).order_by("-version").first()


class DocTemplate(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        APPROVED = "approved", "معتمد"
        STOPPED = "stopped", "موقوف"

    class Kind(models.TextChoices):
        BUILTIN = "builtin", "تصميم النظام"
        LAYOUT = "layout", "تصميم من المحرر"
        DOCX = "docx", "ملف Word مرفوع"
        REFERENCE = "reference", "ملف PDF أو صورة للمرجعية فقط"

    doc_type = models.ForeignKey(DocType, on_delete=models.PROTECT, related_name="templates", verbose_name="نوع المستند")
    name = models.CharField("اسم القالب", max_length=160)
    version = models.PositiveIntegerField("الإصدار", default=1)
    status = models.CharField("الحالة", max_length=10, choices=Status.choices, default=Status.DRAFT)
    kind = models.CharField("مصدر التصميم", max_length=10, choices=Kind.choices, default=Kind.BUILTIN)
    layout = models.JSONField("التصميم", default=dict, blank=True)
    file = models.BinaryField("الملف", null=True, blank=True)
    file_name = models.CharField(max_length=200, blank=True)
    paper = models.CharField("حجم الورق", max_length=10, default="A4")
    landscape = models.BooleanField("أفقي", default=False)
    margins_mm = models.CharField("الهوامش (مم): أعلى، يمين، أسفل، يسار", max_length=40, default="18,16,18,16")
    page_numbers = models.BooleanField("ترقيم الصفحات", default=True)
    show_qr = models.BooleanField("رمز التحقق QR", default=True)
    watermark = models.CharField("علامة مائية", max_length=60, blank=True)
    effective_from = models.DateField("يسري من", default=timezone.localdate)
    note = models.CharField("ملاحظة الإصدار", max_length=250, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    approved_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["doc_type", "-version"]
        unique_together = [("doc_type", "version")]
        verbose_name = "قالب مستند"

    def __str__(self):
        return f"{self.name} — الإصدار {self.version}"

    def margins(self):
        try:
            return [float(x) for x in self.margins_mm.split(",")][:4]
        except ValueError:
            return [18, 16, 18, 16]


class IssuedDocument(models.Model):
    """نسخة المستند كما صدرت. لا تتغير بعد الإصدار؛ الإلغاء يُسجَّل ولا يحذفها."""

    doc_type = models.ForeignKey(DocType, on_delete=models.PROTECT, related_name="issued", verbose_name="نوع المستند")
    template = models.ForeignKey(DocTemplate, on_delete=models.PROTECT, null=True, blank=True, related_name="issued")
    number = models.CharField("الرقم", max_length=60, db_index=True)
    title = models.CharField("العنوان", max_length=250)
    object_type = models.CharField(max_length=60)
    object_id = models.CharField(max_length=60)
    authority_version = models.PositiveIntegerField("نسخة بيانات الهيئة", default=1)
    branch = models.ForeignKey("control.Branch", on_delete=models.PROTECT, null=True, blank=True)
    docx = models.BinaryField(null=True, blank=True)
    pdf = models.BinaryField(null=True, blank=True)
    sha = models.CharField("بصمة PDF", max_length=64)
    context = models.JSONField("البيانات وقت الإصدار", default=dict)
    token = models.CharField(max_length=40, unique=True)
    issued_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name="+")
    issued_at = models.DateTimeField(default=timezone.now)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    cancel_reason = models.CharField(max_length=250, blank=True)
    superseded_by = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-issued_at"]
        verbose_name = "مستند صادر"

    def __str__(self):
        return f"{self.title} {self.number}"

    LOCKED = ("number", "title", "docx", "pdf", "sha", "context", "token", "issued_at", "doc_type_id", "template_id")

    def save(self, *a, **kw):
        if not self.token:
            self.token = secrets.token_urlsafe(18)
        if self.pdf and not self.sha:
            self.sha = hashlib.sha256(bytes(self.pdf)).hexdigest()
        if self.pk:
            old = IssuedDocument.objects.filter(pk=self.pk).values(*self.LOCKED).first()
            if old:
                for k in self.LOCKED:
                    a1, b1 = old[k], getattr(self, k)
                    if isinstance(a1, memoryview):
                        a1 = bytes(a1)
                    if isinstance(b1, memoryview):
                        b1 = bytes(b1)
                    if a1 != b1:
                        raise ValueError("المستند الصادر لا يُعدّل. أصدر نسخة معدلة رسميًا بدلًا منه.")
        super().save(*a, **kw)

    def delete(self, *a, **kw):
        raise ValueError("المستند الصادر لا يُحذف. يمكن إلغاؤه فقط.")

    @property
    def status(self):
        return "cancelled" if self.cancelled_at else "issued"
