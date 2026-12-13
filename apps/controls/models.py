from .identity import symbol
import uuid
from django.db import models as m
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.utils.timezone import localdate
from django.contrib.auth.models import User
from apps.core.models import Establishment, Governorate
from apps.supply.models import InspectionVisit


class Office(m.Model):
    name = m.CharField(
        "اسم الهيئة", max_length=150, default="الهيئة العليا للأدوية والمستلزمات الطبية"
    )
    ministry = m.CharField(
        "الوزارة", max_length=150, default="وزارة الصحة العامة والسكان"
    )
    app = m.CharField("اسم التطبيق", max_length=80, default="منصة الدواء الوطنية")
    address = m.CharField("العنوان", max_length=180, blank=True,default="المركز الرئيسي - عدن - الجمهورية اليمنية")
    phone = m.CharField("الهاتف", max_length=50, blank=True,default="8000860")
    email = m.EmailField("البريد", blank=True,default="info@ysbda.com")
    footer = m.CharField("تذييل المستندات", max_length=250, blank=True)
    logo = m.TextField(blank=True, editable=False,default=symbol)
    verify_base = m.URLField("الرابط العام للخادم دون مسار", blank=True)

    class Meta:
        verbose_name_plural = "هوية الهيئة"


class Branch(m.Model):
    class Level(m.TextChoices):
        CENTER = "center", "المركز الرئيسي"
        BRANCH = "branch", "فرع محافظة"
        OFFICE = "office", "مكتب أو منفذ"

    name = m.CharField("الفرع", max_length=100, unique=True)
    level = m.CharField("مستوى الوحدة", max_length=10, choices=Level.choices, default=Level.BRANCH)
    parent = m.ForeignKey(
        "self", on_delete=m.PROTECT, null=True, blank=True, related_name="children", verbose_name="يتبع"
    )
    lat = m.FloatField("خط العرض", null=True, blank=True)
    lng = m.FloatField("خط الطول", null=True, blank=True)
    code = m.CharField(
        "رمز الفرع",
        max_length=10,
        unique=True,
        validators=[RegexValidator(r"^[A-Z0-9]+$")],
    )
    area = m.ForeignKey(Governorate, on_delete=m.PROTECT, verbose_name="المحافظة")
    address = m.CharField("العنوان", max_length=180)
    phone = m.CharField("الهاتف", max_length=50, blank=True)
    prefix = m.CharField(
        "بادئة التصريح",
        max_length=10,
        default="TRN",
        validators=[RegexValidator(r"^[A-Z0-9]+$")],
    )

    is_closed = m.BooleanField("مغلق إداريًا", default=False)
    closure_reason = m.TextField("سبب الإغلاق", blank=True)
    closed_at = m.DateTimeField("تاريخ الإغلاق", null=True, blank=True)
    closed_by = m.ForeignKey(User, on_delete=m.PROTECT, null=True, blank=True, related_name="+", verbose_name="المسؤول عن الإغلاق")

    class Meta:
        verbose_name_plural = "الفروع وترقيم التصاريح"

    def __str__(self):
        return self.name

    # المركز لا يتبع أحدًا، والفرع يتبع المركز، والمكتب أو المنفذ يتبع فرع محافظة.
    PARENT_LEVEL = {"center": None, "branch": "center", "office": "branch"}

    def clean(self):
        wanted = self.PARENT_LEVEL.get(self.level)
        if wanted is None and self.parent_id:
            raise ValidationError("المركز الرئيسي لا يتبع وحدة أخرى")
        if self.parent_id and self.parent.level != wanted:
            raise ValidationError("الفرع يتبع المركز، والمكتب أو المنفذ يتبع فرع محافظة")
        if self.level == "office" and not self.parent_id:
            raise ValidationError("حدد فرع المحافظة الذي يتبعه المكتب أو المنفذ")
        if self.level == "center" and Branch.objects.filter(level="center").exclude(pk=self.pk).exists():
            raise ValidationError("يوجد مركز رئيسي واحد فقط")

    def descendants(self):
        """الوحدة نفسها وكل ما يتبعها (فرع ← مكاتبه، المركز ← الجميع)."""
        ids, frontier = {self.pk}, [self.pk]
        while frontier:
            frontier = list(Branch.objects.filter(parent_id__in=frontier).exclude(pk__in=ids).values_list("pk", flat=True))
            ids.update(frontier)
        return Branch.objects.filter(pk__in=ids)


class BranchMessage(m.Model):
    heading = m.JSONField(default=dict, editable=False)
    received = m.DateTimeField(null=True, editable=False)
    receiver = m.ForeignKey(User, on_delete=m.PROTECT, null=True, editable=False, related_name="+")
    reply_to = m.ForeignKey("self", null=True, on_delete=m.PROTECT, editable=False)
    sender = m.ForeignKey(Branch, on_delete=m.PROTECT, related_name="outgoing_messages", verbose_name="الفرع المرسل")
    recipient = m.ForeignKey(Branch, on_delete=m.PROTECT, null=True, blank=True, related_name="incoming_messages", verbose_name="الفرع المستلم")
    author = m.ForeignKey(User, on_delete=m.PROTECT, verbose_name="المستخدم")
    subject = m.CharField("الموضوع", max_length=150)
    body = m.TextField("المحتوى", max_length=5000)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-id"]
        constraints = [m.CheckConstraint(condition=m.Q(recipient__isnull=True) | ~m.Q(sender=m.F("recipient")), name="different_message_branches")]


class Dated(m.Model):
    reference = m.CharField("مرجع قرار التكليف أو التفويض", max_length=150)
    start = m.DateField("من")
    end = m.DateField("إلى")
    active = m.BooleanField("مفعّل", default=True)

    class Meta:
        abstract = True

    def clean(self):
        if self.start and self.end and self.start > self.end:
            raise ValidationError("نهاية التكليف تسبق بدايته")

    @classmethod
    def current(cls):
        return cls.objects.filter(
            active=True, start__lte=localdate(), end__gte=localdate()
        )


class Mandate(Dated):
    visit = m.OneToOneField(
        InspectionVisit, on_delete=m.CASCADE, verbose_name="زيارة التفتيش"
    )
    officer = m.ForeignKey(User, on_delete=m.PROTECT, verbose_name="المفتش")
    site = m.ForeignKey(Establishment, on_delete=m.PROTECT, verbose_name="المنشأة")
    judicial = m.CharField("مرجع قرار منح الضبطية القضائية", max_length=150)

    class Meta:
        verbose_name_plural = "تكاليف الضبط القضائي"

    def clean(self):
        super().clean()
        if self.visit_id and (
            self.visit.inspector_id != self.officer_id
            or self.visit.establishment_id != self.site_id
        ):
            raise ValidationError("المفتش أو المنشأة لا يطابق الزيارة")


class Grant(Dated):
    user = m.ForeignKey(User, on_delete=m.PROTECT, verbose_name="الموظف")
    branch = m.ForeignKey(Branch, on_delete=m.PROTECT, verbose_name="الفرع")
    create = m.BooleanField("تقديم", default=False)
    review = m.BooleanField("مراجعة وإرجاع", default=False)
    approve = m.BooleanField("إصدار ورفض", default=False)
    revoke = m.BooleanField("إلغاء", default=False)
    dispatch = m.BooleanField("مباشرة النقل وتأكيد الوصول", default=False)
    export = m.BooleanField("تنزيل وطباعة", default=False)

    class Meta:
        verbose_name_plural = "صلاحيات تصاريح النقل"


class Serial(m.Model):
    key = m.CharField(primary_key=True, max_length=48)
    counter = m.PositiveIntegerField(default=0)


class Permit(m.Model):
    class Kind(m.TextChoices):
        SALE = "sale", "نقل بضاعة مباعة"
        RETURN = "return", "رجوع بضاعة إلى الشركة"

    kind = m.CharField("نوع الطلب", max_length=10, choices=Kind.choices, default=Kind.SALE)
    original_invoice = m.CharField("مرجع فاتورة البيع الأصلية", max_length=64, blank=True)
    return_reason = m.TextField("سبب رجوع البضاعة", blank=True)
    token = m.UUIDField(default=uuid.uuid4, unique=True)
    branch = m.ForeignKey(Branch, on_delete=m.PROTECT, verbose_name="الفرع")
    author = m.ForeignKey(User, on_delete=m.PROTECT)
    reviewer = m.ForeignKey(User, on_delete=m.PROTECT, null=True, related_name="+")
    source = m.ForeignKey(Establishment, on_delete=m.PROTECT, verbose_name="المرسل")
    target = m.ForeignKey(
        Establishment, on_delete=m.PROTECT, related_name="+", verbose_name="المستلم"
    )
    driver = m.CharField("اسم السائق", max_length=100)
    vehicle = m.CharField("نوع السيارة", max_length=70)
    plate = m.CharField("رقم اللوحة", max_length=35)
    invoice = m.CharField("رقم الفاتورة", max_length=64)
    date = m.DateField("تاريخ الفاتورة")
    loose = m.PositiveIntegerField("عبوات خارج الكراتين", default=0, blank=True)
    memo = m.CharField("رقم مذكرة الطلب الورقية إن وجدت", max_length=100, blank=True)
    remarks = m.TextField("ملاحظات الطلب", blank=True, max_length=1500)
    cartons = m.PositiveIntegerField("عدد الكراتين")
    expires = m.DateField("آخر يوم للصلاحية", null=True)
    number = m.CharField(max_length=60, unique=True, null=True)
    state = m.CharField(max_length=24, default="مقدم")
    lines = m.JSONField()
    snapshot = m.JSONField(default=dict)
    note = m.TextField(blank=True)

    class Meta:
        constraints = [
            m.UniqueConstraint(
                fields=["source", "invoice", "date"],
                condition=~m.Q(state__in=["ملغى", "مرفوض"]),
                name="active_transport_invoice",
            )
        ]

    @property
    def company(self):
        return self.target if self.kind == self.Kind.RETURN else self.source

    def __str__(self):
        return self.number or f"طلب {self.get_kind_display()} {self.pk}"


class Checklist(m.Model):
    site_kind = m.CharField(
        "نوع المنشأة", choices=Establishment.Kind.choices, max_length=25
    )
    visit_kind = m.CharField(
        "نوع الزيارة", choices=InspectionVisit.Kind.choices, max_length=25
    )
    version = m.CharField("رقم إصدار النموذج", max_length=50)
    reference = m.CharField("مرجع الاعتماد", max_length=180)
    questions = m.TextField("بنود الفحص، كل بند في سطر")
    active = m.BooleanField("ساري", default=False)

    class Meta:
        verbose_name_plural = "نماذج الرقابة والتفتيش"
        constraints = [
            m.UniqueConstraint(
                fields=["site_kind", "visit_kind", "version"], name="inspection_version"
            ),
            m.UniqueConstraint(
                fields=["site_kind", "visit_kind"],
                condition=m.Q(active=True),
                name="active_inspection",
            ),
        ]

    def clean(self):
        lines = [q.strip() for q in self.questions.splitlines() if q.strip()]
        if not lines or len(set(lines)) != len(lines):
            raise ValidationError("أدخل قائمة بنود غير مكررة")
        self.questions = "\n".join(lines)


class Copy(m.Model):
    permit = m.ForeignKey(Permit, on_delete=m.PROTECT)
    fmt = m.CharField(max_length=4)
    payload = m.BinaryField()
    digest = m.CharField(max_length=64)

    class Meta:
        constraints = [
            m.UniqueConstraint(fields=["permit", "fmt"], name="immutable_permit_copy")
        ]


class Access(m.Model):
    user = m.OneToOneField(User, on_delete=m.CASCADE)
    limits = m.JSONField(default=dict)
    reason = m.CharField(max_length=250)


class Layout(m.Model):
    title = m.CharField(max_length=120)
    intro = m.CharField(max_length=400, blank=True)
    fields = m.JSONField()
    author = m.ForeignKey(User, on_delete=m.PROTECT)
    created = m.DateTimeField(auto_now_add=True)


class Regulation(m.Model):
    title = m.CharField("اسم التشريع", max_length=200)
    reference = m.CharField("القرار والمادة والإصدار", max_length=180)
    scope = m.CharField("نطاق التطبيق", max_length=220)
    operation = m.CharField("الإجراء", max_length=160)
    role = m.CharField("صاحب الاختصاص", max_length=160)
    effective = m.DateField("بداية السريان", null=True, blank=True)
    source = m.URLField("مرجع النص", blank=True)
    note = m.TextField("نص المادة والملاحظات")
    status = m.CharField(
        "المطابقة",
        choices=[(s, s) for s in ("يحتاج مراجعة", "جزئي", "غير مطابق", "مطابق")],
        default="يحتاج مراجعة",
        max_length=25,
    )

    class Meta:
        verbose_name_plural = "مصفوفة المطابقة التشريعية"


class Posting(m.Model):
    """جهة عمل الموظف ونطاق البيانات الذي يراه: وحدته، أو محافظته، أو كل الجمهورية."""

    class Scope(m.TextChoices):
        UNIT = "unit", "وحدته وما يتبعها"
        AREA = "area", "كل وحدات محافظته"
        NATIONAL = "national", "كل الجمهورية"

    user = m.OneToOneField(User, on_delete=m.CASCADE, related_name="posting", verbose_name="الموظف")
    unit = m.ForeignKey(Branch, on_delete=m.PROTECT, related_name="staff", verbose_name="جهة العمل")
    scope = m.CharField("نطاق البيانات", max_length=10, choices=Scope.choices, default=Scope.UNIT)
    title = m.CharField("المسمى الوظيفي", max_length=120, blank=True)
    reference = m.CharField("مرجع قرار التعيين", max_length=150)

    class Meta:
        verbose_name_plural = "تعيين الموظفين في الوحدات"

    def __str__(self):
        return f"{self.user} - {self.unit}"


class Escalation(m.Model):
    """قرار حساس يرفعه الفرع أو المكتب إلى المركز الرئيسي ليعتمده."""

    class Kind(m.TextChoices):
        CLOSURE = "closure", "إغلاق منشأة"
        DESTRUCTION = "destruction", "إتلاف أدوية"
        SEIZURE = "seizure", "ضبط ومصادرة"
        LICENSE = "license", "ترخيص أو استثناء"
        OTHER = "other", "موضوع آخر"

    class State(m.TextChoices):
        PENDING = "pending", "بانتظار قرار المركز"
        APPROVED = "approved", "معتمد"
        REJECTED = "rejected", "مرفوض"
        RETURNED = "returned", "معاد للاستكمال"

    number = m.CharField("الرقم", max_length=30, unique=True, editable=False)
    branch = m.ForeignKey(Branch, on_delete=m.PROTECT, related_name="escalations", verbose_name="الوحدة الرافعة")
    author = m.ForeignKey(User, on_delete=m.PROTECT, related_name="+", verbose_name="مقدم الطلب")
    kind = m.CharField("القرار المطلوب", max_length=15, choices=Kind.choices)
    site = m.ForeignKey(
        Establishment, on_delete=m.PROTECT, null=True, blank=True, related_name="+", verbose_name="المنشأة المعنية"
    )
    subject = m.CharField("الموضوع", max_length=150)
    body = m.TextField("المبررات والتفاصيل", max_length=5000)
    state = m.CharField("الحالة", max_length=10, choices=State.choices, default=State.PENDING)
    decided_by = m.ForeignKey(User, on_delete=m.PROTECT, null=True, blank=True, related_name="+", verbose_name="صاحب القرار")
    decided_at = m.DateTimeField("تاريخ القرار", null=True, blank=True)
    decision = m.TextField("قرار المركز", blank=True)
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-id"]
        verbose_name_plural = "طلبات التصعيد للمركز"

    def __str__(self):
        return self.number or self.subject


class Circular(m.Model):
    """تعميم أو قرار يصدره المركز فيصل إلى كل الوحدات أو إلى وحدات محددة، وتؤكد كل وحدة استلامه."""

    class Kind(m.TextChoices):
        NOTICE = "notice", "تعميم"
        RECALL = "recall", "قرار سحب"
        URGENT = "urgent", "تنبيه عاجل"

    number = m.CharField("الرقم", max_length=30, unique=True, editable=False)
    kind = m.CharField("النوع", max_length=10, choices=Kind.choices, default=Kind.NOTICE)
    title = m.CharField("العنوان", max_length=150)
    body = m.TextField("النص", max_length=5000)
    everyone = m.BooleanField("لكل الفروع والمكاتب", default=True)
    targets = m.ManyToManyField(Branch, blank=True, related_name="circulars", verbose_name="الوحدات المستهدفة")
    source = m.CharField("المرجع", max_length=60, blank=True)
    author = m.ForeignKey(User, on_delete=m.PROTECT, null=True, blank=True, related_name="+", verbose_name="المصدر")
    created = m.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-id"]
        verbose_name_plural = "التعاميم والقرارات للفروع"

    def __str__(self):
        return self.number or self.title

    def units(self):
        return Branch.objects.all() if self.everyone else self.targets.all()


class Receipt(m.Model):
    circular = m.ForeignKey(Circular, on_delete=m.CASCADE, related_name="receipts")
    unit = m.ForeignKey(Branch, on_delete=m.PROTECT, related_name="+")
    user = m.ForeignKey(User, on_delete=m.PROTECT, related_name="+")
    at = m.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [m.UniqueConstraint(fields=["circular", "unit"], name="one_receipt_per_unit")]
