"""تصاريح نقل الأدوية والمستلزمات الطبية: الطلب، والمراجعة، والاعتماد، والإصدار، والتنفيذ، والتحقق."""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import Establishment

USER = settings.AUTH_USER_MODEL


class Vehicle(models.Model):
    plate = models.CharField("رقم السيارة", max_length=30, unique=True)
    kind = models.ForeignKey("control.RefItem", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                             limit_choices_to={"category": "vehicle_kind"}, verbose_name="نوع السيارة")
    color = models.CharField("اللون", max_length=30, blank=True)
    cooled = models.BooleanField("مكيفة أو مبردة", default=False)
    owner = models.ForeignKey(Establishment, on_delete=models.SET_NULL, null=True, blank=True, related_name="vehicles",
                              verbose_name="المنشأة المالكة")
    active = models.BooleanField("مفعلة", default=True)
    created_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.kind or ''} {self.plate}".strip()


class Driver(models.Model):
    name = models.CharField("اسم السائق", max_length=120)
    id_no = models.CharField("رقم الهوية", max_length=30, unique=True)
    phone = models.CharField("الهاتف", max_length=30, blank=True)
    license_no = models.CharField("رقم رخصة القيادة", max_length=30, blank=True)
    establishment = models.ForeignKey(Establishment, on_delete=models.SET_NULL, null=True, blank=True, related_name="drivers")
    active = models.BooleanField("مفعل", default=True)

    def __str__(self):
        return self.name


class TransportPermit(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "مسودة"
        SUBMITTED = "submitted", "مقدَّم"
        UNDER_REVIEW = "under_review", "قيد المراجعة"
        NEEDS_COMPLETION = "needs_completion", "بانتظار استكمال"
        AWAITING_APPROVAL = "awaiting_approval", "بانتظار الاعتماد"
        APPROVED = "approved", "معتمد"
        ISSUED = "issued", "صادر"
        IN_EXECUTION = "in_execution", "قيد التنفيذ"
        EXECUTED = "executed", "منفذ"
        REJECTED = "rejected", "مرفوض"
        CANCELLED = "cancelled", "ملغى"
        EXPIRED = "expired", "منتهي الصلاحية"
        SUSPENDED = "suspended", "موقوف"

    class Use(models.TextChoices):
        SINGLE = "single", "استخدام واحد"
        MULTI = "multi", "متعدد خلال المدة"

    number = models.CharField("رقم التصريح", max_length=60, blank=True, db_index=True)
    request_no = models.CharField("رقم الطلب", max_length=60, blank=True, db_index=True)
    status = models.CharField("الحالة", max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    kind = models.ForeignKey("control.RefItem", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                             limit_choices_to={"category": "permit_kind"}, verbose_name="نوع التصريح")
    transport_mode = models.ForeignKey("control.RefItem", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                       limit_choices_to={"category": "transport_mode"}, verbose_name="وسيلة النقل")
    use = models.CharField("الاستخدام", max_length=10, choices=Use.choices, default=Use.SINGLE)
    branch = models.ForeignKey("control.Branch", on_delete=models.PROTECT, null=True, blank=True, verbose_name="الفرع المختص")
    department = models.ForeignKey("control.Department", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    subject = models.CharField("الموضوع", max_length=120, default="نقل أدوية")
    sender = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="permits_sent", verbose_name="الجهة المرسلة")
    receiver = models.ForeignKey(Establishment, on_delete=models.PROTECT, null=True, blank=True, related_name="permits_received",
                                 verbose_name="الجهة المستلمة (إن كانت مسجلة)")
    receiver_name = models.CharField("اسم الجهة المستلمة", max_length=160, blank=True)
    receiver_address = models.CharField("عنوان الجهة المستلمة", max_length=200, blank=True)
    from_place = models.CharField("من", max_length=120)
    to_place = models.CharField("إلى", max_length=120)
    goods_type = models.CharField("نوع البضاعة", max_length=120, default="أدوية")
    cartons = models.PositiveIntegerField("عدد الكراتين", default=0)
    invoice_no = models.CharField("رقم الفاتورة", max_length=60, blank=True)
    invoice_date = models.DateField("تاريخ الفاتورة", null=True, blank=True)
    vehicle = models.ForeignKey(Vehicle, on_delete=models.PROTECT, null=True, blank=True, verbose_name="السيارة")
    driver = models.ForeignKey(Driver, on_delete=models.PROTECT, null=True, blank=True, verbose_name="السائق")
    travel_date = models.DateField("تاريخ النقل", null=True, blank=True)
    valid_days = models.PositiveSmallIntegerField("مدة الصلاحية (أيام)", default=5)
    valid_until = models.DateField("صالح حتى", null=True, blank=True)
    notes = models.TextField("ملاحظات", blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.PROTECT, related_name="permits_created")
    assigned_to = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="permits_assigned",
                                    verbose_name="المسند إليه")
    reviewed_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    document = models.ForeignKey("docs.IssuedDocument", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    source = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="copies",
                               verbose_name="منسوخ أو معدل عن")
    is_amendment = models.BooleanField(default=False)
    status_reason = models.CharField("سبب آخر قرار", max_length=250, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "تصريح نقل"

    def __str__(self):
        return self.number or self.request_no or f"طلب {self.pk}"

    EDITABLE = {Status.DRAFT, Status.NEEDS_COMPLETION, Status.SUBMITTED, Status.UNDER_REVIEW}
    LIVE = {Status.ISSUED, Status.IN_EXECUTION}

    @property
    def editable(self):
        return self.status in self.EDITABLE

    @property
    def receiver_label(self):
        return self.receiver.name if self.receiver else self.receiver_name

    def totals(self):
        items = list(self.items.all())
        return len(items), sum(i.total for i in items)


class PermitItem(models.Model):
    permit = models.ForeignKey(TransportPermit, on_delete=models.CASCADE, related_name="items")
    line = models.PositiveIntegerField(default=0)
    product = models.ForeignKey("registry.Product", on_delete=models.PROTECT, null=True, blank=True)
    batch = models.ForeignKey("supply.Batch", on_delete=models.PROTECT, null=True, blank=True)
    trade_name = models.CharField("الاسم التجاري", max_length=160)
    generic_name = models.CharField("الاسم العلمي", max_length=160, blank=True)
    dosage_form = models.CharField("الشكل الصيدلاني", max_length=60, blank=True)
    strength = models.CharField("التركيز", max_length=60, blank=True)
    pack = models.CharField("العبوة", max_length=80, blank=True)
    manufacturer = models.CharField("الشركة المصنعة", max_length=160, blank=True)
    country = models.CharField("بلد المنشأ", max_length=80, blank=True)
    reg_no = models.CharField("رقم التسجيل", max_length=40, blank=True)
    batch_no = models.CharField("رقم التشغيلة", max_length=40, blank=True)
    mfg_date = models.DateField("تاريخ الإنتاج", null=True, blank=True)
    exp_date = models.DateField("تاريخ الانتهاء", null=True, blank=True)
    unit = models.CharField("الوحدة", max_length=30, blank=True)
    qty = models.PositiveIntegerField("الكمية", default=0)
    bonus = models.PositiveIntegerField("الكمية المجانية", default=0)
    note = models.CharField("ملاحظات", max_length=200, blank=True)
    source = models.CharField("مصدر البيانات", max_length=12, default="manual")
    verified = models.BooleanField("مطابق للسجل", default=False)
    flags = models.CharField("تنبيهات للمراجعة", max_length=300, blank=True)

    class Meta:
        ordering = ["line", "pk"]

    @property
    def total(self):
        return (self.qty or 0) + (self.bonus or 0)

    def as_doc(self):
        f = lambda d: d.strftime("%Y/%m/%d") if d else ""  # noqa: E731
        return {"trade_name": self.trade_name, "generic_name": self.generic_name, "dosage_form": self.dosage_form,
                "strength": self.strength, "pack": self.pack, "manufacturer": self.manufacturer, "country": self.country,
                "reg_no": self.reg_no, "batch": self.batch_no, "mfg_date": f(self.mfg_date), "exp_date": f(self.exp_date),
                "unit": self.unit, "qty": self.qty, "bonus": self.bonus, "total": self.total, "note": self.note}


class PermitAttachment(models.Model):
    permit = models.ForeignKey(TransportPermit, on_delete=models.CASCADE, related_name="attachments")
    kind = models.ForeignKey("control.RefItem", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                             limit_choices_to={"category": "attachment_kind"})
    name = models.CharField(max_length=200)
    data = models.BinaryField()
    mime = models.CharField(max_length=80)
    size = models.PositiveIntegerField()
    uploaded_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name="+")
    uploaded_at = models.DateTimeField(default=timezone.now)


class PermitEvent(models.Model):
    permit = models.ForeignKey(TransportPermit, on_delete=models.CASCADE, related_name="events")
    at = models.DateTimeField(default=timezone.now)
    user = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name="+")
    action = models.CharField(max_length=60)
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    note = models.TextField(blank=True)

    class Meta:
        ordering = ["at", "pk"]


class PermitExecution(models.Model):
    permit = models.ForeignKey(TransportPermit, on_delete=models.CASCADE, related_name="executions")
    at = models.DateTimeField(default=timezone.now)
    by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name="+")
    place = models.CharField("المكان أو النقطة", max_length=160)
    note = models.CharField("ملاحظة", max_length=250, blank=True)
    final = models.BooleanField("وصلت الشحنة واكتمل النقل", default=False)

    class Meta:
        ordering = ["at"]
