"""السجلات المرجعية المشتركة: المحافظات، المنشآت، الصيادلة، المستخدمون وأدوارهم، المخالفات والغرامات، وسجل التدقيق."""

from django.conf import settings
from django.db import models
from django.utils import timezone


class Governorate(models.Model):
    name = models.CharField("المحافظة", max_length=80, unique=True)

    class Meta:
        verbose_name = "محافظة"
        verbose_name_plural = "المحافظات"

    def __str__(self):
        return self.name


class Pharmacist(models.Model):
    name = models.CharField("الاسم", max_length=120)
    practice_license = models.CharField("رقم ترخيص مزاولة المهنة", max_length=40, unique=True)

    class Meta:
        verbose_name = "صيدلي"
        verbose_name_plural = "الصيادلة"

    def __str__(self):
        return self.name


class Establishment(models.Model):
    class Kind(models.TextChoices):
        MANUFACTURER = "manufacturer", "مصنع محلي"
        AGENT = "agent", "وكيل"
        IMPORTER = "importer", "مستورد"
        WAREHOUSE = "warehouse", "مخزن أدوية"
        PHARMACY = "pharmacy", "صيدلية"
        DEVICES = "devices", "مستودع مستلزمات"

    class License(models.TextChoices):
        ACTIVE = "active", "سارٍ"
        EXPIRED = "expired", "منتهٍ"
        SUSPENDED = "suspended", "موقوف"
        CANCELLED = "cancelled", "ملغى"

    uid = models.CharField("الرقم الموحد", max_length=20, unique=True, editable=False)
    name = models.CharField("الاسم", max_length=160)
    name_en = models.CharField("الاسم بالإنجليزية", max_length=160, blank=True)
    kind = models.CharField("النوع", max_length=20, choices=Kind.choices)
    cr_number = models.CharField("رقم السجل التجاري", max_length=40)
    governorate = models.ForeignKey(Governorate, on_delete=models.PROTECT, verbose_name="المحافظة")
    address = models.CharField("العنوان", max_length=200, blank=True)
    lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    # BR-13: الصيدلي المسؤول مرتبط بمنشأة واحدة فقط (يفرضه قيد OneToOne في قاعدة البيانات)
    pharmacist = models.OneToOneField(Pharmacist, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name="establishment", verbose_name="الصيدلي المسؤول")
    license_status = models.CharField("حالة الترخيص", max_length=20, choices=License.choices, default=License.ACTIVE)
    license_expiry = models.DateField("تاريخ انتهاء الترخيص")
    risk_score = models.PositiveSmallIntegerField("درجة المخاطر", default=50)

    class Meta:
        verbose_name = "منشأة"
        verbose_name_plural = "المنشآت"
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.uid:
            last = Establishment.objects.order_by("-id").first()
            self.uid = f"EST-{(last.id + 1 if last else 1):05d}"
        super().save(*args, **kwargs)

    @property
    def license_valid(self):
        return self.license_status == self.License.ACTIVE and self.license_expiry >= timezone.localdate()

    @property
    def days_to_expiry(self):
        return (self.license_expiry - timezone.localdate()).days

    def __str__(self):
        return self.name


class Profile(models.Model):
    class Role(models.TextChoices):
        ADMIN = "admin", "مسؤول النظام"
        RECEPTION = "reception", "موظف الاستقبال"
        REVIEWER = "reviewer", "المقيّم الفني"
        HEAD = "head", "رئيس القسم"
        COMMITTEE = "committee", "عضو لجنة"
        DG = "dg", "المدير التنفيذي"
        INSPECTOR = "inspector", "مفتش"
        PORT = "port", "موظف المنفذ"
        LAB = "lab", "محلل مختبر"
        PV = "pv", "مقيّم اليقظة الدوائية"
        FINANCE = "finance", "الموظف المالي"
        AUDITOR = "auditor", "مدقق"
        EST_MANAGER = "est_manager", "مدير المنشأة"
        EST_PHARMACIST = "est_pharmacist", "الصيدلي المسؤول"
        EST_STAFF = "est_staff", "موظف المنشأة"

    STAFF_ROLES = {"admin", "reception", "reviewer", "head", "committee", "dg", "port", "lab", "pv", "finance", "auditor"}
    FACILITY_ROLES = {"est_manager", "est_pharmacist", "est_staff"}

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile")
    full_name = models.CharField("الاسم", max_length=120)
    role = models.CharField("الدور", max_length=20, choices=Role.choices)
    establishment = models.ForeignKey(Establishment, on_delete=models.CASCADE, null=True, blank=True,
                                      verbose_name="المنشأة", related_name="users")
    governorate = models.ForeignKey(Governorate, on_delete=models.SET_NULL, null=True, blank=True,
                                    verbose_name="نطاق المحافظة")
    # BR-07: صلات عضو اللجنة بالشركات تمنعه آليًا من التصويت على ملفاتها
    conflicts = models.ManyToManyField(Establishment, blank=True, related_name="conflicted_members",
                                       verbose_name="جهات له صلة بها")

    class Meta:
        verbose_name = "ملف مستخدم"
        verbose_name_plural = "ملفات المستخدمين"

    @property
    def is_staff_role(self):
        return self.role in self.STAFF_ROLES

    @property
    def is_facility_role(self):
        return self.role in self.FACILITY_ROLES

    @property
    def can_submit(self):
        """موظف المنشأة يحفظ المسودات فقط؛ المدير والصيدلي المسؤول يقدّمان."""
        return self.role in {"est_manager", "est_pharmacist"}

    def __str__(self):
        return f"{self.full_name} ({self.get_role_display()})"


class Violation(models.Model):
    establishment = models.ForeignKey(Establishment, on_delete=models.CASCADE, related_name="violations")
    article = models.CharField("المادة القانونية", max_length=120)
    description = models.TextField("الوصف")
    critical = models.BooleanField("حرجة", default=False)
    is_open = models.BooleanField("مفتوحة", default=True)
    created_at = models.DateTimeField(default=timezone.now)
    # البند من جدول الجزاءات في اللائحة، ورقم التكرار، ومهلة التصحيح إن وُجدت
    rule = models.ForeignKey("compliance.PenaltyRule", on_delete=models.PROTECT, null=True, blank=True,
                             related_name="violations", verbose_name="بند الجزاء")
    repeat_no = models.PositiveSmallIntegerField("رقم التكرار", default=1)
    fix_by = models.DateField("آخر موعد للتصحيح", null=True, blank=True)
    assessed_amount = models.PositiveIntegerField("الغرامة المحسوبة", null=True, blank=True)

    class Meta:
        verbose_name = "مخالفة"
        verbose_name_plural = "المخالفات"


class Fine(models.Model):
    establishment = models.ForeignKey(Establishment, on_delete=models.CASCADE, related_name="fines")
    violation = models.ForeignKey(Violation, on_delete=models.SET_NULL, null=True, blank=True)
    amount = models.PositiveIntegerField("المبلغ")
    reason = models.CharField("السبب", max_length=200)
    paid_at = models.DateTimeField(null=True, blank=True)
    waived_at = models.DateTimeField("أُعفي منها بقبول التظلم", null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "غرامة"
        verbose_name_plural = "الغرامات"

    @property
    def is_paid(self):
        return self.paid_at is not None


class AuditLog(models.Model):
    """سجل تدقيق للإضافة فقط (NFR-08): لا يُعدَّل ولا يُحذف."""

    at = models.DateTimeField(default=timezone.now, db_index=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    action = models.CharField(max_length=60)
    object_type = models.CharField(max_length=60)
    object_id = models.CharField(max_length=60)
    detail = models.TextField(blank=True)

    @property
    def object_label(self):
        """اسم نوع السجل بالعربية بدل اسمه البرمجي."""
        names = {"Application": "طلب", "Attachment": "مرفق", "Event": "حدث", "Invoice": "فاتورة", "StageReview": "تقييم مرحلة",
                 "Clarification": "استيضاح", "Vote": "صوت لجنة", "Decision": "قرار", "Certificate": "شهادة",
                 "ImportPermit": "إذن استيراد", "Shipment": "شحنة", "Batch": "تشغيلة", "Sample": "عينة",
                 "LabResult": "نتيجة تحليل", "Movement": "حركة دواء", "Recall": "قرار سحب", "RecallNotice": "إخطار سحب",
                 "Alert": "تنبيه", "Report": "بلاغ", "InspectionVisit": "زيارة تفتيش", "SeizureLine": "صنف مضبوط"}
        if self.object_type in names:
            return names[self.object_type]
        from django.apps import apps
        for m in apps.get_models():
            if m.__name__ == self.object_type:
                return m._meta.verbose_name
        return self.object_type

    class Meta:
        ordering = ["-at"]
        verbose_name = "قيد تدقيق"
        verbose_name_plural = "سجل التدقيق"

    def save(self, *args, **kwargs):
        if self.pk:
            raise PermissionError("سجل التدقيق لا يقبل التعديل")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("سجل التدقيق لا يقبل الحذف")


def audit(user, action, obj, detail=""):
    AuditLog.objects.create(
        user=user if getattr(user, "is_authenticated", False) else None,
        action=action,
        object_type=obj.__class__.__name__,
        object_id=str(getattr(obj, "pk", "")),
        detail=detail,
    )
