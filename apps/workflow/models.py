"""الطلب الموحد لكل الخدمات ودورة حياته العشرية، والرسوم والفواتير، والاستيضاحات، والتقييم متعدد المراحل، واللجان، والقرارات والشهادات."""

import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import Establishment
from apps.registry.models import Product


class Service(models.TextChoices):
    EST_RENEW = "EST", "تجديد ترخيص منشأة"
    REG_NEW = "REG", "تسجيل دواء جديد"
    PRICING = "PRC", "طلب تسعير"
    IMPORT = "IMP", "إذن استيراد"


# مسار التقييم داخل «قيد التقييم» لكل خدمة (REG-03 للتسجيل)
SERVICE_STAGES = {
    Service.REG_NEW: [("admin", "إداري"), ("quality", "الجودة"), ("efficacy", "الفعالية والسلامة"), ("labeling", "النشرة والعبوة")],
    Service.PRICING: [("pricing", "مراجعة التسعير")],
    Service.IMPORT: [("import", "مراجعة إذن الاستيراد")],
    Service.EST_RENEW: [("license", "مراجعة الترخيص")],
}

# المستندات الإلزامية لكل خدمة (قابلة للإعداد، EST-02 وREG-01)
REQUIRED_DOCS = {
    Service.REG_NEW: ["الوحدة 1: البيانات الإدارية", "الوحدة 2: الملخصات", "الوحدة 3: الجودة",
                      "الوحدة 4: الدراسات غير السريرية", "الوحدة 5: الدراسات السريرية أو التكافؤ الحيوي", "نموذج العبوة والنشرة"],
    Service.PRICING: ["فاتورة سعر المصنع CIF", "أسعار بلد المنشأ", "أسعار الدول المرجعية"],
    # لائحة 333 م6: الموافقة المسبقة بطلب كتابي ببيانات الشحنة وفاتورة مبدئية؛ ومستندات الفسح تُطابق في المنفذ
    Service.IMPORT: ["طلب كتابي ببيانات الشحنة", "الفاتورة المبدئية (بروفورما)"],
    Service.EST_RENEW: ["السجل التجاري ساري", "ترخيص مزاولة المهنة للصيدلي المسؤول", "عقد إيجار أو ملكية الموقع"],
}

SERVICE_SLA_DAYS = {Service.REG_NEW: 90, Service.PRICING: 30, Service.IMPORT: 7, Service.EST_RENEW: 14}

# الخدمات التي تمر بلجنة قبل الاعتماد
COMMITTEE_SERVICES = {Service.REG_NEW}


class Status(models.TextChoices):
    DRAFT = "draft", "مسودة"
    SUBMITTED = "submitted", "مقدَّم"
    AWAITING_PAYMENT = "awaiting_payment", "بانتظار السداد"
    COMPLETENESS = "completeness", "فحص الاكتمال"
    UNDER_REVIEW = "under_review", "قيد التقييم"
    AWAITING_APPLICANT = "awaiting_applicant", "بانتظار رد المنشأة"
    AWAITING_DECISION = "awaiting_decision", "بانتظار القرار"
    APPROVED = "approved", "معتمد"
    REJECTED = "rejected", "مرفوض"
    CLOSED = "closed", "مغلق لعدم الرد"


FINAL_STATUSES = {Status.APPROVED, Status.REJECTED, Status.CLOSED}
LIFECYCLE = [Status.SUBMITTED, Status.AWAITING_PAYMENT, Status.COMPLETENESS, Status.UNDER_REVIEW, Status.AWAITING_DECISION]


class FeeSchedule(models.Model):
    """FIN-01: جدول رسوم بتاريخ نفاذ ورقم قرار."""

    service = models.CharField("الخدمة", max_length=3, choices=Service.choices)
    amount = models.PositiveIntegerField("الرسوم")
    decision_no = models.CharField("رقم القرار", max_length=40)
    effective_from = models.DateField("تاريخ النفاذ")

    class Meta:
        verbose_name = "رسم خدمة"
        verbose_name_plural = "جدول الرسوم"
        ordering = ["-effective_from"]

    @classmethod
    def fee_for(cls, service):
        row = cls.objects.filter(service=service, effective_from__lte=timezone.localdate()).order_by("-effective_from").first()
        return row.amount if row else 0


class Application(models.Model):
    number = models.CharField("رقم الطلب", max_length=30, unique=True, editable=False)
    service = models.CharField("نوع الخدمة", max_length=3, choices=Service.choices)
    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="applications",
                                      verbose_name="المنشأة")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, null=True, blank=True, related_name="applications",
                                verbose_name="المنتج المعني")
    data = models.JSONField("بيانات الطلب", default=dict, blank=True)
    status = models.CharField("الحالة", max_length=20, choices=Status.choices, default=Status.DRAFT)
    stage = models.CharField("المرحلة", max_length=20, blank=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name="assigned_applications", verbose_name="المسند إليه")
    created_at = models.DateTimeField(default=timezone.now)
    submitted_at = models.DateTimeField(null=True, blank=True)
    review_started_at = models.DateTimeField(null=True, blank=True)
    due_date = models.DateField("الموعد النهائي", null=True, blank=True)
    paused_days = models.PositiveIntegerField("الأيام الموقوفة", default=0)
    paused_since = models.DateField(null=True, blank=True)
    reply_deadline = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "طلب"
        verbose_name_plural = "الطلبات"
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.number:
            year = timezone.localdate().year
            n = Application.objects.filter(service=self.service, number__startswith=f"{self.service}-{year}-").count() + 1
            self.number = f"{self.service}-{year}-{n:04d}"
        super().save(*args, **kwargs)

    @property
    def is_final(self):
        return self.status in FINAL_STATUSES

    @property
    def stages(self):
        return SERVICE_STAGES[self.service]

    @property
    def days_left(self):
        if not self.due_date or self.is_final:
            return None
        return (self.due_date - timezone.localdate()).days

    @property
    def title(self):
        d = self.data or {}
        if self.service == Service.REG_NEW:
            return f"{d.get('trade_name', '')} {d.get('strength', '')}".strip()
        if self.service == Service.IMPORT and self.product:
            return f"{self.product} — {int(d.get('quantity', 0)):,} عبوة"
        if self.product:
            return str(self.product)
        return self.establishment.name

    def __str__(self):
        return self.number


class Attachment(models.Model):
    """المرفقات بإصدارات ولا تُحذف. في النموذج التجريبي يُسجَّل اسم الملف فقط."""

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="attachments")
    name = models.CharField(max_length=160)
    required = models.BooleanField(default=True)
    file_name = models.CharField(max_length=200, blank=True)
    version = models.PositiveSmallIntegerField(default=1)
    uploaded_at = models.DateTimeField(null=True, blank=True)

    @property
    def provided(self):
        return bool(self.file_name)


class Event(models.Model):
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="events")
    at = models.DateTimeField(default=timezone.now)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    text = models.CharField(max_length=300)

    class Meta:
        ordering = ["at", "id"]


class Invoice(models.Model):
    application = models.OneToOneField(Application, on_delete=models.CASCADE, related_name="invoice")
    amount = models.PositiveIntegerField()
    reference = models.CharField("الرقم المرجعي", max_length=30, unique=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    @staticmethod
    def new_reference():
        return "PAY-" + secrets.token_hex(4).upper()


class StageReview(models.Model):
    class Rec(models.TextChoices):
        APPROVE = "approve", "أوصي بالاعتماد"
        REJECT = "reject", "أوصي بالرفض"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="reviews")
    stage = models.CharField(max_length=20)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    recommendation = models.CharField(max_length=10, choices=Rec.choices)
    note = models.TextField(blank=True)
    at = models.DateTimeField(default=timezone.now)


class Clarification(models.Model):
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="clarifications")
    question = models.TextField()
    asked_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    asked_at = models.DateTimeField(default=timezone.now)
    answer = models.TextField(blank=True)
    answered_at = models.DateTimeField(null=True, blank=True)


class CommitteeSession(models.Model):
    title = models.CharField(max_length=120)
    date = models.DateField()
    agenda = models.ManyToManyField(Application, blank=True, related_name="sessions")
    closed = models.BooleanField(default=False)
    minutes = models.TextField("المحضر", blank=True)

    class Meta:
        ordering = ["-date"]

    def __str__(self):
        return self.title


class Vote(models.Model):
    class Choice(models.TextChoices):
        YES = "yes", "موافق"
        NO = "no", "غير موافق"
        ABSTAIN = "abstain", "ممتنع"

    session = models.ForeignKey(CommitteeSession, on_delete=models.CASCADE, related_name="votes")
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="votes")
    member = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    choice = models.CharField(max_length=10, choices=Choice.choices)
    no_conflict_declared = models.BooleanField(default=False)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        unique_together = [("session", "application", "member")]


class Decision(models.Model):
    """BR-08: القرار المعتمد لا يُعدَّل ولا يُحذف؛ يُلغى أو يُعدَّل بقرار لاحق مرتبط به."""

    class Kind(models.TextChoices):
        APPROVE = "approve", "اعتماد"
        REJECT = "reject", "رفض"
        CLOSE = "close", "إغلاق لعدم الرد"
        REVOKE = "revoke", "إلغاء قرار سابق"

    number = models.CharField(max_length=30, unique=True)
    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="decisions")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True)
    at = models.DateTimeField(default=timezone.now)
    note = models.TextField(blank=True)
    supersedes = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="superseded_by")

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("القرار المعتمد لا يُعدَّل (BR-08)")
        if not self.number:
            self.number = f"DEC-{timezone.localdate().year}-{Decision.objects.count() + 1:05d}"
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("القرار المعتمد لا يُحذف (BR-08)")


class Certificate(models.Model):
    class Kind(models.TextChoices):
        PRODUCT = "product", "شهادة تسجيل دواء"
        LICENSE = "license", "ترخيص منشأة"
        PRICE = "price", "قرار سعر"
        IMPORT = "import", "إذن استيراد"
        RELEASE = "release", "إذن فسح"

    code = models.CharField(max_length=16, unique=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    application = models.ForeignKey(Application, on_delete=models.PROTECT, null=True, blank=True, related_name="certificates")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, null=True, blank=True, related_name="certificates")
    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, null=True, blank=True, related_name="certificates")
    title = models.CharField(max_length=200)
    issued_on = models.DateField(default=timezone.localdate)
    valid_until = models.DateField(null=True, blank=True)
    revoked = models.BooleanField(default=False)

    class Meta:
        ordering = ["-issued_on", "-id"]

    @staticmethod
    def new_code():
        return secrets.token_hex(5).upper()

    @property
    def is_valid(self):
        return not self.revoked and (self.valid_until is None or self.valid_until >= timezone.localdate())
