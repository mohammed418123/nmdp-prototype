"""ما تطلبه لوائح الهيئة: جدول المخالفات والجزاءات، محاضر الضبط والإتلاف، الشكاوى والتظلمات، وتعيين الموزعين.

المراجع:
- لائحة تنظيم صناعة وتجارة الأدوية (قرار مجلس الوزراء 333 لسنة 2004 وتعديلاته).
- اللائحة الضبطية للرقابة والتفتيش الدوائي (القرار الإداري 3 لسنة 2014).
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import Establishment, Governorate, Violation


class Regulation(models.TextChoices):
    TRADE = "333/2004", "لائحة صناعة وتجارة الأدوية 333/2004"
    INSPECTION = "3/2014", "لائحة الرقابة والتفتيش 3/2014"


class PenaltyRule(models.Model):
    """بند من جداول الجزاءات كما ورد في اللائحة، ليختار منه المفتش بدل كتابة المادة والمبلغ يدويًا."""

    class Basis(models.TextChoices):
        FIXED = "fixed", "مبلغ ثابت"
        PER_ITEM = "per_item", "مبلغ عن كل صنف"
        PERCENT = "percent", "نسبة من قيمة البضاعة"
        NONE = "none", "إجراء دون غرامة مالية"

    code = models.CharField("الرمز", max_length=20, unique=True)
    regulation = models.CharField("اللائحة", max_length=10, choices=Regulation.choices)
    article = models.CharField("المادة", max_length=10)
    item = models.CharField("البند", max_length=10, blank=True)
    title = models.CharField("المخالفة", max_length=200)
    basis = models.CharField("أساس الغرامة", max_length=10, choices=Basis.choices)
    amount = models.PositiveIntegerField("المبلغ (ريال)", default=0)
    percent = models.DecimalField("النسبة %", max_digits=5, decimal_places=2, default=0)
    doubles_on_repeat = models.BooleanField("تضاعف عند التكرار", default=False)
    repeat_action = models.CharField("الإجراء عند التكرار", max_length=200, blank=True)
    grace_days = models.PositiveSmallIntegerField("مهلة التصحيح قبل الغرامة (أيام)", default=0)
    confiscation = models.BooleanField("مصادرة", default=False)
    critical = models.BooleanField("جسيمة", default=False)
    measures = models.CharField("إجراءات أخرى", max_length=250, blank=True)
    amount_confirmed = models.BooleanField("المبلغ مؤكد من النص", default=True)

    class Meta:
        verbose_name = "بند جزاء"
        verbose_name_plural = "جدول المخالفات والجزاءات"
        ordering = ["regulation", "id"]

    @property
    def reference(self):
        ref = f"{self.get_regulation_display()}، المادة {self.article}"
        return f"{ref}، البند {self.item}" if self.item else ref

    @property
    def amount_text(self):
        if self.basis == self.Basis.FIXED:
            return f"{self.amount:,} ريال"
        if self.basis == self.Basis.PER_ITEM:
            return f"{self.amount:,} ريال عن كل صنف"
        if self.basis == self.Basis.PERCENT:
            return f"{self.percent.normalize()}% من قيمة البضاعة"
        return "دون غرامة مالية"

    def __str__(self):
        return f"{self.title} ({self.reference})"


class Seizure(models.Model):
    """محضر الضبط (لائحة التفتيش م18 إلى م22): حجز وسحب عينة للمختبر ثم إفراج أو مصادرة وإتلاف."""

    class Status(models.TextChoices):
        AT_LAB = "at_lab", "محجوز والعينات في المختبر"
        RELEASED = "released", "أُفرج عنه لمطابقة التحليل"
        CONFISCATED = "confiscated", "مصادر بانتظار الإتلاف"
        REANALYSIS = "reanalysis", "إعادة تحليل بطلب صاحب الشأن"
        DESTROYED = "destroyed", "أُتلف"

    number = models.CharField("رقم المحضر", max_length=30, unique=True)
    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="seizures", verbose_name="المنشأة")
    inspector = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", verbose_name="المفتش")
    rule = models.ForeignKey(PenaltyRule, on_delete=models.PROTECT, null=True, blank=True, verbose_name="المخالفة")
    reason = models.TextField("سبب الضبط")
    at = models.DateTimeField("تاريخ المحضر", default=timezone.now)
    closure_days = models.PositiveSmallIntegerField("إغلاق المنشأة (أيام)", default=0)
    violator_signed = models.BooleanField("وقّع المخالف على المحضر", default=False)
    refusal_note = models.CharField("سبب عدم التوقيع", max_length=200, blank=True)
    status = models.CharField("الحالة", max_length=20, choices=Status.choices, default=Status.AT_LAB)
    settled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    settled_at = models.DateTimeField(null=True, blank=True)
    reanalysis_requested_by = models.CharField("طالب إعادة التحليل", max_length=120, blank=True)
    reanalysis_lab = models.CharField("المختبر المعتمد لإعادة التحليل", max_length=160, blank=True)

    class Meta:
        verbose_name = "محضر ضبط"
        verbose_name_plural = "محاضر الضبط"
        ordering = ["-at"]

    @property
    def is_open(self):
        return self.status in (self.Status.AT_LAB, self.Status.CONFISCATED, self.Status.REANALYSIS)

    def __str__(self):
        return self.number


class SeizureLine(models.Model):
    seizure = models.ForeignKey(Seizure, on_delete=models.CASCADE, related_name="lines")
    batch = models.ForeignKey("supply.Batch", on_delete=models.PROTECT, related_name="seizure_lines", verbose_name="التشغيلة")
    quantity = models.PositiveIntegerField("الكمية المحجوزة")
    sample = models.ForeignKey("supply.Sample", on_delete=models.PROTECT, null=True, blank=True, related_name="+")


class Destruction(models.Model):
    """محضر الإتلاف (لائحة التفتيش م42 وم43): بحضور لجنة من النيابة والصحة البيئية والتجارة وعلى نفقة المنشأة."""

    class Source(models.TextChoices):
        SEIZURE = "seizure", "مصادرة بمحضر ضبط"
        NEAR_EXPIRY = "near_expiry", "طلب إتلاف من المنشأة لأصناف منتهية أو قريبة الانتهاء"

    number = models.CharField("رقم المحضر", max_length=30, unique=True)
    source = models.CharField("المصدر", max_length=20, choices=Source.choices)
    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="destructions", verbose_name="المنشأة")
    seizure = models.OneToOneField(Seizure, on_delete=models.PROTECT, null=True, blank=True, related_name="destruction")
    lines = models.JSONField("الأصناف", default=list)  # [{batch_id, quantity}]
    requested_at = models.DateTimeField(default=timezone.now)
    prosecution_rep = models.CharField("مندوب النيابة", max_length=120, blank=True)
    env_health_rep = models.CharField("مندوب صحة البيئة", max_length=120, blank=True)
    trade_rep = models.CharField("مندوب وزارة التجارة", max_length=120, blank=True)
    trader_present = models.BooleanField("حضر صاحب المنشأة أو مندوبه", default=False)
    cost = models.PositiveIntegerField("تكلفة الإتلاف على المنشأة (ريال)", default=0)
    done_at = models.DateTimeField("تاريخ الإتلاف", null=True, blank=True)
    done_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "محضر إتلاف"
        verbose_name_plural = "محاضر الإتلاف"
        ordering = ["-requested_at"]


class Complaint(models.Model):
    """الشكاوى (لائحة التفتيش م15 إلى م17) والتظلم من محاضر التفتيش (م8)."""

    class Kind(models.TextChoices):
        COMPLAINT = "complaint", "شكوى ضد منشأة"
        GRIEVANCE = "grievance", "تظلم من محضر مخالفة"

    class Status(models.TextChoices):
        RECEIVED = "received", "مستلمة وتدرسها الإدارة المختصة"
        REFERRED = "referred", "رُفعت لرئيس الهيئة للبت"
        ACCEPTED = "accepted", "قُبلت"
        REJECTED = "rejected", "رُفضت"

    number = models.CharField("الرقم", max_length=30, unique=True)
    kind = models.CharField("النوع", max_length=20, choices=Kind.choices)
    complainant_name = models.CharField("اسم مقدم الشكوى", max_length=120)
    complainant_phone = models.CharField("الهاتف", max_length=30)
    complainant_address = models.CharField("العنوان", max_length=200)
    establishment = models.ForeignKey(Establishment, on_delete=models.PROTECT, null=True, blank=True, related_name="complaints",
                                      verbose_name="المنشأة المشكو منها")
    violation = models.ForeignKey(Violation, on_delete=models.PROTECT, null=True, blank=True, related_name="grievances",
                                  verbose_name="المحضر المتظلم منه")
    subject = models.CharField("الموضوع", max_length=200)
    details = models.TextField("التفاصيل")
    received_at = models.DateTimeField(default=timezone.now)
    status = models.CharField("الحالة", max_length=20, choices=Status.choices, default=Status.RECEIVED)
    study_note = models.TextField("رأي الإدارة المختصة", blank=True)
    referred_at = models.DateTimeField(null=True, blank=True)
    decision_due = models.DateField("موعد البت", null=True, blank=True)
    decision_reason = models.TextField("أسباب القرار", blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "شكوى أو تظلم"
        verbose_name_plural = "الشكاوى والتظلمات"
        ordering = ["-received_at"]

    @property
    def is_late(self):
        return self.status == self.Status.REFERRED and self.decision_due and self.decision_due < timezone.localdate()


class DistributorAppointment(models.Model):
    """تعيين موزع لمستورد أو وكيل في محافظة (لائحة 333 م51: خمسة موزعين على الأكثر في المحافظة)."""

    principal = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="distributors", verbose_name="المستورد أو الوكيل")
    distributor = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="principals_served", verbose_name="الموزع")
    governorate = models.ForeignKey(Governorate, on_delete=models.PROTECT, verbose_name="المحافظة")
    since = models.DateField("من تاريخ", default=timezone.localdate)
    active = models.BooleanField("ساري", default=True)

    class Meta:
        verbose_name = "تعيين موزع"
        verbose_name_plural = "تعيينات الموزعين"
        unique_together = [("principal", "distributor", "governorate")]
