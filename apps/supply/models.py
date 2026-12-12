"""الاستيراد والفسح، التشغيلات، العينات والمختبر، حركات التتبع، السحب، البلاغات، والتفتيش."""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import Establishment, Violation
from apps.registry.models import Product
from apps.workflow.models import Application


class ImportPermit(models.Model):
    number = models.CharField(max_length=30, unique=True)
    application = models.OneToOneField(Application, on_delete=models.PROTECT, related_name="permit")
    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="permits")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="permits")
    quantity = models.PositiveIntegerField("الكمية المأذونة")
    remaining = models.PositiveIntegerField("الرصيد المتبقي")
    port = models.CharField("المنفذ المتوقع", max_length=80)
    valid_until = models.DateField("صالح حتى")
    exceptional = models.BooleanField("مسار استثنائي (IMP-02)", default=False)

    @property
    def is_valid(self):
        return self.valid_until >= timezone.localdate() and self.remaining > 0


class Shipment(models.Model):
    class Status(models.TextChoices):
        ARRIVED = "arrived", "وصلت"
        INSPECTED = "inspected", "طوبقت"
        SAMPLED = "sampled", "سُحبت عينة"
        RELEASED = "released", "مفرج عنها"
        HELD = "held", "محجوزة"
        REJECTED = "rejected", "مرفوضة"

    number = models.CharField(max_length=30, unique=True)
    permit = models.ForeignKey(ImportPermit, on_delete=models.PROTECT, related_name="shipments")
    bill_of_lading = models.CharField("بوليصة الشحن", max_length=40)
    port = models.CharField("المنفذ", max_length=80)
    arrived_at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ARRIVED)
    inspection_note = models.TextField("ملاحظات المطابقة", blank=True)
    temperature_ok = models.BooleanField("ظروف النقل والحرارة سليمة", null=True)
    label_ok = models.BooleanField("العبوة والملصق مطابقان", null=True)
    label_checks = models.JSONField("بيانات العبوة الإلزامية (لائحة 333 م22)", default=dict, blank=True)
    release_docs = models.JSONField("مستندات الفسح (لائحة 333 م6)", default=dict, blank=True)

    class Meta:
        ordering = ["-arrived_at"]


class Batch(models.Model):
    class Status(models.TextChoices):
        AWAITING = "awaiting", "بانتظار الفحص"
        RELEASED = "released", "مفرج"
        HELD = "held", "محجوز"
        RECALLED = "recalled", "مسحوب"
        DESTROYED = "destroyed", "متلف"

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="batches")
    number = models.CharField("رقم التشغيلة", max_length=40)
    mfg_date = models.DateField("تاريخ الإنتاج")
    exp_date = models.DateField("تاريخ الانتهاء")
    quantity = models.PositiveIntegerField("الكمية (عبوة)")
    shipment = models.ForeignKey(Shipment, on_delete=models.PROTECT, null=True, blank=True, related_name="batches")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.AWAITING)

    class Meta:
        unique_together = [("product", "number")]
        ordering = ["-mfg_date"]

    @property
    def is_expired(self):
        return self.exp_date < timezone.localdate()

    @property
    def remaining_fraction(self):
        total = (self.exp_date - self.mfg_date).days or 1
        return max(0, (self.exp_date - timezone.localdate()).days) / total

    def __str__(self):
        return f"{self.product.trade_name} / {self.number}"


class Sample(models.Model):
    class Reason(models.TextChoices):
        NEW = "new", "منتج جديد"
        SUPPLIER = "supplier", "مورد بسجل سيئ"
        RANDOM = "random", "اختيار عشوائي"
        COMPLAINT = "complaint", "بناءً على بلاغ"
        SEIZURE = "seizure", "محضر ضبط"

    code = models.CharField(max_length=20, unique=True)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="samples")
    reason = models.CharField(max_length=20, choices=Reason.choices)
    taken_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    taken_at = models.DateTimeField(default=timezone.now)
    received_at_lab = models.DateTimeField(null=True, blank=True)


class LabResult(models.Model):
    """LAB-03: نتيجة يدخلها محلل وتُعتمد بمراجعة محلل ثانٍ."""

    sample = models.OneToOneField(Sample, on_delete=models.PROTECT, related_name="result")
    tests = models.JSONField(default=list)  # [{name, limit_min, limit_max, unit, value, pass}]
    conforming = models.BooleanField()
    analyst = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    entered_at = models.DateTimeField(default=timezone.now)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    certificate_no = models.CharField(max_length=30, blank=True)

    @property
    def approved(self):
        return self.approved_at is not None


class Movement(models.Model):
    class Kind(models.TextChoices):
        RELEASE = "release", "إفراج من المنفذ"
        RECEIVE = "receive", "استلام"
        SALE = "sale", "بيع"
        DISPENSE = "dispense", "صرف للمريض"
        RETURN = "return", "مرتجع"
        DESTRUCTION = "destruction", "إتلاف"

    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    from_est = models.ForeignKey(Establishment, on_delete=models.PROTECT, null=True, blank=True, related_name="out_movements")
    to_est = models.ForeignKey(Establishment, on_delete=models.PROTECT, null=True, blank=True, related_name="in_movements")
    quantity = models.PositiveIntegerField()
    unit_price = models.PositiveIntegerField(null=True, blank=True)
    invoice_no = models.CharField("رقم الفاتورة الرسمية", max_length=40, blank=True)
    at = models.DateTimeField(default=timezone.now)
    idempotency_key = models.CharField(max_length=80, unique=True, null=True, blank=True)

    class Meta:
        ordering = ["-at", "-id"]


class Recall(models.Model):
    class Grade(models.IntegerChoices):
        ONE = 1, "الدرجة الأولى: خطر على الحياة"
        TWO = 2, "الدرجة الثانية"
        THREE = 3, "الدرجة الثالثة"

    number = models.CharField(max_length=30, unique=True)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="recalls")
    grade = models.PositiveSmallIntegerField(choices=Grade.choices)
    reason = models.TextField()
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-at"]

    @property
    def ack_count(self):
        return self.notices.exclude(acknowledged_at=None).count()


class RecallNotice(models.Model):
    recall = models.ForeignKey(Recall, on_delete=models.CASCADE, related_name="notices")
    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="recall_notices")
    quantity_held = models.PositiveIntegerField()
    notified_at = models.DateTimeField(default=timezone.now)
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    quantity_stopped = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        unique_together = [("recall", "establishment")]


class Alert(models.Model):
    """تنبيهات آلية: تعارض في التتبع (TRK-04) ومخالفة سعرية (BR-14) وإشارات السلامة (PV-04)."""

    class Kind(models.TextChoices):
        TRACKING = "tracking", "تعارض في التتبع"
        PRICE = "price", "مخالفة سعرية"
        SIGNAL = "signal", "إشارة سلامة"
        LICENSE = "license", "انتهاء ترخيص"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    message = models.CharField(max_length=300)
    establishment = models.ForeignKey(Establishment, on_delete=models.CASCADE, null=True, blank=True, related_name="alerts")
    batch = models.ForeignKey(Batch, on_delete=models.CASCADE, null=True, blank=True)
    at = models.DateTimeField(default=timezone.now)
    resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ["-at"]


class Report(models.Model):
    """بلاغات المواطن والطبيب والصيدلي (PUB-03، PV-01، PV-02)."""

    class Kind(models.TextChoices):
        ADVERSE = "adverse", "عرض جانبي"
        SUSPECT = "suspect", "دواء مشبوه أو مزيف"
        PRICE = "price", "سعر مخالف"

    class Severity(models.TextChoices):
        SERIOUS = "serious", "خطير"
        NON_SERIOUS = "non_serious", "غير خطير"

    number = models.CharField(max_length=20, unique=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    reporter_type = models.CharField(max_length=20, default="مواطن")
    product_text = models.CharField(max_length=160)
    product = models.ForeignKey(Product, on_delete=models.SET_NULL, null=True, blank=True)
    batch_text = models.CharField(max_length=40, blank=True)
    description = models.TextField()
    serious_outcome = models.CharField(max_length=40, blank=True)  # وفاة، تنويم، إعاقة
    severity = models.CharField(max_length=20, choices=Severity.choices, default=Severity.NON_SERIOUS)
    governorate = models.CharField(max_length=80, blank=True)
    photo_name = models.CharField(max_length=200, blank=True)
    at = models.DateTimeField(default=timezone.now)
    causality = models.CharField("تقييم السببية", max_length=40, blank=True)
    closed = models.BooleanField(default=False)

    class Meta:
        ordering = ["-at"]


class InspectionVisit(models.Model):
    class Kind(models.TextChoices):
        PRE_LICENSE = "pre", "ترخيص مسبق"
        ROUTINE = "routine", "دورية"
        SURPRISE = "surprise", "مفاجئة"
        FOLLOW_UP = "follow", "متابعة مخالفة"
        COMPLAINT = "complaint", "بناءً على بلاغ"

    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="visits")
    inspector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="visits")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    # الأنواع التفصيلية الاثني عشر من «البيانات المرجعية» (زيارة ترخيص، حملة، متابعة سحب، فحص تخزين...)
    visit_kind = models.ForeignKey("control.RefItem", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                   limit_choices_to={"category": "visit_kind"}, verbose_name="نوع الزيارة")
    planned_for = models.DateField()
    done_at = models.DateTimeField(null=True, blank=True)
    checklist = models.JSONField(default=dict, blank=True)
    findings = models.TextField(blank=True)
    violation = models.ForeignKey(Violation, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["planned_for"]
