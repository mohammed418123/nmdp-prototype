"""مركز الإعدادات وإدارة النظام: هوية الهيئة، الفروع والإدارات، الإعدادات العامة، الموظفون،
الأدوار والصلاحيات والتفويض، البيانات المرجعية، وتسلسل أرقام المستندات."""

import hashlib

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone

from apps.core.models import Governorate

from . import catalog

USER = settings.AUTH_USER_MODEL


# ---------------- هوية الهيئة ----------------

class AuthorityProfile(models.Model):
    """بيانات الهيئة الرسمية. كل حفظ يُنشئ نسخة جديدة؛ المستندات الصادرة تحتفظ بالنسخة التي صدرت بها
    فلا يتغير مستند سابق إذا تغير الاسم أو الشعار لاحقًا."""

    version = models.PositiveIntegerField("رقم النسخة", default=1)
    republic = models.CharField("اسم الجمهورية", max_length=120, default="الجمهورية اليمنية")
    republic_en = models.CharField("اسم الجمهورية بالإنجليزية", max_length=120, default="Republic of Yemen")
    ministry = models.CharField("اسم الوزارة", max_length=160, default="وزارة الصحة العامة والسكان")
    ministry_en = models.CharField("اسم الوزارة بالإنجليزية", max_length=160, default="Ministry of Public Health & Population")
    name = models.CharField("اسم الهيئة", max_length=200, default="الهيئة العليا للأدوية والمستلزمات الطبية")
    official_name = models.CharField("الاسم الرسمي الكامل", max_length=250, blank=True)
    short_name = models.CharField("الاسم المختصر", max_length=60, default="الهيئة العليا للأدوية")
    name_en = models.CharField("الاسم بالإنجليزية", max_length=200, default="Supreme Board of Drugs & Medical Appliances")
    app_name = models.CharField("اسم التطبيق", max_length=80, default="منصة الدواء الوطنية")
    address = models.CharField("العنوان الرئيسي", max_length=200, blank=True)
    governorate = models.CharField("المحافظة", max_length=80, blank=True)
    district = models.CharField("المديرية", max_length=80, blank=True)
    area = models.CharField("المنطقة", max_length=80, blank=True)
    street = models.CharField("الشارع", max_length=120, blank=True)
    geo = models.CharField("الموقع الجغرافي (خط العرض، خط الطول)", max_length=60, blank=True)
    phones = models.CharField("أرقام الهواتف", max_length=120, blank=True)
    email = models.CharField("البريد الإلكتروني", max_length=120, blank=True)
    website = models.CharField("الموقع الإلكتروني", max_length=120, blank=True)
    po_box = models.CharField("صندوق البريد", max_length=40, blank=True)
    complaints_contact = models.CharField("بيانات التواصل والشكاوى", max_length=200, blank=True)
    head_name = models.CharField("اسم رئيس الهيئة", max_length=120, blank=True)
    exec_name = models.CharField("اسم المسؤول التنفيذي", max_length=120, blank=True)
    signatories = models.TextField("المسؤولون المخولون بالتوقيع (سطر لكل واحد: الاسم — الصفة)", blank=True)
    doc_header = models.TextField("الترويسة الرسمية للمستندات (سطر لكل سطر)", blank=True)
    doc_footer = models.TextField("التذييل الرسمي للمستندات", blank=True)
    watermark = models.CharField("العلامة المائية", max_length=80, blank=True, default="")
    color = models.CharField("اللون الرسمي الأساسي", max_length=7, default="#0b6e4f")
    color2 = models.CharField("اللون الثانوي", max_length=7, default="#e7f3ee")
    font = models.CharField("الخط المعتمد", max_length=60, default="Noto Naskh Arabic")
    saved_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    saved_at = models.DateTimeField(default=timezone.now)
    note = models.CharField("سبب التعديل", max_length=200, blank=True)

    LOGO_KINDS = [("republic", "شعار الجمهورية"), ("ministry", "شعار الوزارة"), ("authority", "شعار الهيئة"),
                  ("app", "شعار التطبيق"), ("icon", "أيقونة التطبيق"), ("login", "صورة شاشة الدخول")]

    class Meta:
        ordering = ["-version"]
        verbose_name = "نسخة بيانات الهيئة"
        verbose_name_plural = "نسخ بيانات الهيئة"

    def __str__(self):
        return f"{self.name} (نسخة {self.version})"

    @classmethod
    def current(cls):
        obj = cls.objects.first()
        return obj or cls.objects.create()

    def logo(self, kind):
        return Logo.objects.filter(kind=kind, created_at__lte=self.saved_at).order_by("-created_at").first() \
            or Logo.objects.filter(kind=kind).order_by("created_at").first()

    def header_lines(self):
        return [x.strip() for x in (self.doc_header or "").splitlines() if x.strip()] or \
            [self.republic, self.ministry, self.name]

    def as_context(self):
        return {"name": self.name, "short_name": self.short_name, "official_name": self.official_name or self.name,
                "name_en": self.name_en, "republic": self.republic, "ministry": self.ministry,
                "republic_en": self.republic_en, "ministry_en": self.ministry_en, "app_name": self.app_name, "version": self.version,
                "address": " - ".join(x for x in [self.governorate, self.district, self.area, self.street, self.address] if x),
                "phones": self.phones, "email": self.email, "website": self.website, "po_box": self.po_box,
                "head_name": self.head_name, "exec_name": self.exec_name, "footer": self.doc_footer}


class Logo(models.Model):
    """الشعارات والصور: كل رفع نسخة جديدة، والقديمة تبقى للمستندات السابقة."""
    kind = models.CharField(max_length=20, choices=AuthorityProfile.LOGO_KINDS)
    data = models.BinaryField()
    mime = models.CharField(max_length=40)
    sha = models.CharField(max_length=64)
    created_at = models.DateTimeField(default=timezone.now)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]


# ---------------- الإعدادات العامة ----------------

GENERAL_DEFAULTS = {
    "language": "ar", "timezone": "Asia/Aden", "calendar": "both", "date_format": "d/m/Y", "time_format": "H:i",
    "currency": "YER", "currencies": "YER, USD, SAR", "fx_source": "البنك المركزي اليمني (إدخال يدوي)",
    "work_days": "السبت، الأحد، الاثنين، الثلاثاء، الأربعاء، الخميس", "work_hours": "08:00-14:00",
    "number_digits": "western", "paper": "A4", "print_margin_mm": 15,
    "notify_inapp": True, "notify_email": False, "notify_sms": False,
    "attach_max_mb": 10, "attach_types": "pdf, jpg, png, docx, xlsx, csv",
    "archive_years": 10, "backup_every_hours": 24, "backup_keep": 14,
    "email_host": "", "email_sender": "", "sms_gateway": "", "integrations": "",
    "mode": "trial", "public_url": "", "permit_valid_days": 5,
    "permit_addressees": "الأخ/ مدير عام شرطة المحافظة|المحترم\nالأخ/ قائد قوات الأمن الخاص|المحترم\nالإخوة/ مسؤولو النقاط الأمنية والعسكرية|المحترمون",
    "permit_conditions": "لا مانع لدينا من نقلها بحسب المعلومات المشار إليها أعلاه على أن تكون وسيلة النقل مكيفة وبحسب الوثائق المرفقة والموقعة والمختومة من قبلنا.",
    "permit_notes": "هذا التصريح صالح للمدة المبينة فيه فقط من تاريخه.\nأي تعديل أو شطب أو إضافة يلغي التصريح.",
    "setup_done": False,
}


class GeneralSettings(models.Model):
    data = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get(cls):
        obj = cls.objects.first() or cls.objects.create(data={})
        merged = dict(GENERAL_DEFAULTS)
        merged.update(obj.data or {})
        return merged

    @classmethod
    def put(cls, values):
        obj = cls.objects.first() or cls.objects.create(data={})
        before = dict(obj.data or {})
        obj.data = {**before, **values}
        obj.save()
        return before


class Holiday(models.Model):
    date = models.DateField("التاريخ", unique=True)
    name = models.CharField("المناسبة", max_length=120)

    class Meta:
        ordering = ["date"]


# ---------------- البيانات المرجعية ----------------

class RefItem(models.Model):
    category = models.CharField("الفئة", max_length=30, choices=catalog.REF_CATEGORIES, db_index=True)
    code = models.CharField("الرمز", max_length=30)
    name = models.CharField("الاسم", max_length=160)
    name_en = models.CharField("الاسم بالإنجليزية", max_length=160, blank=True)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    governorate = models.ForeignKey(Governorate, on_delete=models.PROTECT, null=True, blank=True, verbose_name="المحافظة")
    order = models.PositiveIntegerField("الترتيب", default=0)
    active = models.BooleanField("مفعل", default=True)

    class Meta:
        ordering = ["category", "order", "name"]
        unique_together = [("category", "code")]
        verbose_name = "بند مرجعي"
        verbose_name_plural = "البيانات المرجعية"

    def __str__(self):
        return self.name

    @classmethod
    def of(cls, category, active=True):
        qs = cls.objects.filter(category=category)
        return qs.filter(active=True) if active else qs


# ---------------- الفروع والإدارات ----------------

class Branch(models.Model):
    class Kind(models.TextChoices):
        HQ = "hq", "المركز الرئيسي"
        BRANCH = "branch", "فرع"
        OFFICE = "office", "مكتب صحة"
        PORT_LAND = "port_land", "منفذ بري"
        PORT_SEA = "port_sea", "منفذ بحري"
        PORT_AIR = "port_air", "منفذ جوي"

    code = models.CharField("الرمز", max_length=12, unique=True)
    name = models.CharField("الاسم", max_length=120)
    name_en = models.CharField("الاسم بالإنجليزية", max_length=120, blank=True)
    kind = models.CharField("النوع", max_length=12, choices=Kind.choices, default=Kind.BRANCH)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children",
                               verbose_name="يتبع")
    governorate = models.ForeignKey(Governorate, on_delete=models.PROTECT, null=True, blank=True, related_name="authority_branches", verbose_name="المحافظة")
    district = models.CharField("المديرية", max_length=80, blank=True)
    address = models.CharField("العنوان", max_length=200, blank=True)
    phones = models.CharField("الهواتف", max_length=120, blank=True)
    email = models.CharField("البريد", max_length=120, blank=True)
    jurisdiction = models.ManyToManyField(Governorate, blank=True, related_name="branches_in",
                                          verbose_name="نطاق الاختصاص الجغرافي")
    manager = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="managed_branches",
                                verbose_name="المسؤول")
    header_line = models.CharField("سطر الفرع في الترويسة", max_length=120, blank=True)
    signatory_name = models.CharField("اسم الموقّع عن الفرع", max_length=120, blank=True)
    signatory_title = models.CharField("صفة الموقّع", max_length=160, blank=True)
    footer = models.CharField("تذييل مستندات الفرع (العنوان والهاتف)", max_length=250, blank=True)
    services = models.JSONField("الخدمات المسموح بها", default=list, blank=True)
    own_sequence = models.BooleanField("تسلسل أرقام مستقل للفرع", default=False)
    active = models.BooleanField("مفعل", default=True)

    class Meta:
        ordering = ["kind", "name"]
        verbose_name = "فرع"
        verbose_name_plural = "الفروع والمكاتب والمنافذ"

    def __str__(self):
        return self.name

    def allows(self, service):
        return not self.services or service in self.services


class Department(models.Model):
    class Level(models.TextChoices):
        DEPARTMENT = "department", "إدارة"
        SECTION = "section", "قسم"

    code = models.CharField("الرمز", max_length=12)
    name = models.CharField("الاسم", max_length=120)
    level = models.CharField("المستوى", max_length=12, choices=Level.choices, default=Level.DEPARTMENT)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, null=True, blank=True, related_name="departments",
                               verbose_name="الفرع")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="sections",
                               verbose_name="الإدارة الأم")
    active = models.BooleanField("مفعل", default=True)

    class Meta:
        ordering = ["branch__name", "level", "name"]
        unique_together = [("branch", "code")]
        verbose_name = "إدارة أو قسم"
        verbose_name_plural = "الإدارات والأقسام"

    def __str__(self):
        return self.name

    @property
    def department(self):
        return self.parent if self.level == "section" and self.parent else self


# ---------------- الموظف ----------------

class Employee(models.Model):
    user = models.OneToOneField(USER, on_delete=models.CASCADE, related_name="employee")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, null=True, blank=True, verbose_name="الفرع")
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True, verbose_name="الإدارة أو القسم")
    manager = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="reports_to_me",
                                verbose_name="المسؤول المباشر")
    job_title = models.ForeignKey(RefItem, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
                                  limit_choices_to={"category": "job_title"}, verbose_name="المسمى الوظيفي")
    employee_no = models.CharField("الرقم الوظيفي", max_length=30, blank=True)
    phone = models.CharField("الهاتف", max_length=30, blank=True)
    email = models.CharField("البريد", max_length=120, blank=True)
    photo = models.BinaryField(null=True, blank=True)
    photo_mime = models.CharField(max_length=40, blank=True)
    appointment_no = models.CharField("رقم قرار التعيين", max_length=40, blank=True)
    appointment_date = models.DateField("تاريخ قرار التعيين", null=True, blank=True)
    assignment_no = models.CharField("رقم قرار التكليف", max_length=40, blank=True)
    assignment_date = models.DateField("تاريخ قرار التكليف", null=True, blank=True)
    judicial_no = models.CharField("رقم قرار صفة الضبطية القضائية", max_length=40, blank=True)
    judicial_until = models.DateField("صفة الضبطية سارية حتى", null=True, blank=True)
    account_expires = models.DateField("ينتهي الحساب في", null=True, blank=True)
    must_change_password = models.BooleanField(default=False)
    suspended_at = models.DateTimeField(null=True, blank=True)
    suspend_reason = models.CharField("سبب الإيقاف", max_length=200, blank=True)
    substitute = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="substituting_for",
                                   verbose_name="البديل أثناء الإجازة")
    on_leave_until = models.DateField("في إجازة حتى", null=True, blank=True)
    denied = models.JSONField("صلاحيات ممنوعة عن هذا الموظف تحديدًا", default=list, blank=True)

    def __str__(self):
        return str(self.user)

    @property
    def expired(self):
        return bool(self.account_expires and self.account_expires < timezone.localdate())


# ---------------- الأدوار والصلاحيات ----------------

class Role(models.Model):
    code = models.CharField("الرمز", max_length=30, unique=True)
    name = models.CharField("الاسم", max_length=120)
    description = models.CharField("الوصف", max_length=250, blank=True)
    is_group = models.BooleanField("مجموعة صلاحيات إضافية", default=False)
    system = models.BooleanField("دور أساسي في النظام", default=False)
    default_scope = models.CharField("نطاق الرؤية الافتراضي", max_length=12, choices=catalog.SCOPES, default="all")
    active = models.BooleanField("مفعل", default=True)
    copied_from = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["is_group", "name"]
        verbose_name = "دور"
        verbose_name_plural = "الأدوار"

    def __str__(self):
        return self.name

    def perm_set(self):
        return set(self.perms.values_list("module", "action"))


class RolePerm(models.Model):
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name="perms")
    module = models.CharField(max_length=20)
    action = models.CharField(max_length=20)

    class Meta:
        unique_together = [("role", "module", "action")]


class UserRole(models.Model):
    """إسناد دور لموظف، مستندًا إلى قرار، بنطاق رؤية ومدة."""
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="role_grants")
    role = models.ForeignKey(Role, on_delete=models.PROTECT, related_name="grants", verbose_name="الدور")
    scope = models.CharField("نطاق الرؤية", max_length=12, choices=catalog.SCOPES, default="all")
    branches = models.ManyToManyField(Branch, blank=True, verbose_name="الفروع المحددة")
    basis_type = models.CharField("السند", max_length=12, choices=catalog.BASIS_TYPES, default="none")
    basis_no = models.CharField("رقم القرار", max_length=40, blank=True)
    basis_date = models.DateField("تاريخ القرار", null=True, blank=True)
    starts = models.DateField("يبدأ", default=timezone.localdate)
    ends = models.DateField("ينتهي", null=True, blank=True)
    primary = models.BooleanField("الدور الأساسي", default=False)
    granted_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    granted_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-primary", "role__name"]

    def __str__(self):
        return f"{self.role} ← {self.user}"

    @property
    def active(self):
        today = timezone.localdate()
        return self.revoked_at is None and self.starts <= today and (self.ends is None or self.ends >= today)

    def legal_problems(self, perms=None):
        """الصلاحيات التي لا يسندها قرار هذا الإسناد."""
        problems = []
        if self.basis_type != "none" and (not self.basis_no or not self.basis_date):
            problems.append("اكتب رقم القرار وتاريخه")
        for module, action in sorted(perms if perms is not None else self.role.perm_set()):
            ok, why = catalog.basis_ok(module, action, self.basis_type)
            if not ok:
                problems.append(why)
        return problems


class Delegation(models.Model):
    class Kind(models.TextChoices):
        DELEGATION = "delegation", "تفويض مؤقت"
        SUBSTITUTE = "substitute", "بديل أثناء الإجازة"

    kind = models.CharField("النوع", max_length=12, choices=Kind.choices, default=Kind.DELEGATION)
    from_user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="delegated_out", verbose_name="المفوِّض")
    to_user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="delegated_in", verbose_name="المفوَّض إليه")
    modules = models.JSONField("الوحدات المفوضة (فارغ = كل ما يملكه المفوِّض)", default=list, blank=True)
    decision_no = models.CharField("رقم قرار التفويض", max_length=40)
    decision_date = models.DateField("تاريخ القرار")
    starts = models.DateField("من", default=timezone.localdate)
    ends = models.DateField("إلى")
    reason = models.CharField("السبب", max_length=200, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-starts"]

    @property
    def active(self):
        today = timezone.localdate()
        return self.revoked_at is None and self.starts <= today <= self.ends

    @property
    def status(self):
        today = timezone.localdate()
        if self.revoked_at:
            return "ملغى"
        if self.ends < today:
            return "منتهٍ"
        if self.starts > today:
            return "لم يبدأ"
        return "ساري"

    def clean(self):
        if self.from_user_id and self.from_user_id == self.to_user_id:
            raise ValidationError("لا يفوّض الموظف نفسه.")
        if self.ends and self.starts and self.ends < self.starts:
            raise ValidationError("تاريخ النهاية قبل البداية.")


class UserSession(models.Model):
    """جلسات الدخول والأجهزة: تُسجَّل عند الدخول ويمكن إنهاؤها من الإدارة."""
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="nmdp_sessions")
    session_key = models.CharField(max_length=64, db_index=True)
    ip = models.CharField(max_length=60, blank=True)
    device = models.CharField(max_length=250, blank=True)
    started_at = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)
    ended_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-last_seen"]

    @property
    def device_label(self):
        d = self.device or ""
        if "NMDP" in d or "; wv)" in d:
            return "تطبيق الهاتف"
        if "Android" in d:
            return "متصفح أندرويد"
        if "iPhone" in d or "iPad" in d:
            return "آيفون"
        if "Windows" in d:
            return "ويندوز"
        if "Mac OS" in d:
            return "ماك"
        if "Linux" in d:
            return "لينكس"
        return "جهاز غير معروف"


class ErrorLog(models.Model):
    at = models.DateTimeField(default=timezone.now)
    path = models.CharField(max_length=250)
    user = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    error = models.TextField()

    class Meta:
        ordering = ["-at"]


class Backup(models.Model):
    at = models.DateTimeField(default=timezone.now)
    name = models.CharField(max_length=120)
    size = models.PositiveBigIntegerField(default=0)
    by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    ok = models.BooleanField(default=True)
    note = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-at"]


# ---------------- تسلسل الأرقام ----------------

class Sequence(models.Model):
    class Reset(models.TextChoices):
        YEAR = "year", "سنويًا"
        MONTH = "month", "شهريًا"
        NEVER = "never", "لا يُعاد"

    code = models.CharField("رمز المستند", max_length=20, unique=True)
    name = models.CharField("المستند", max_length=120)
    prefix = models.CharField("البادئة", max_length=20)
    dept_code = models.CharField("رمز الإدارة", max_length=12, blank=True)
    pattern = models.CharField("الصيغة", max_length=80, default="{prefix}/{year}/{seq}",
                               help_text="المتاح: {prefix} {branch} {dept} {year} {month} {seq}")
    digits = models.PositiveSmallIntegerField("عدد الخانات", default=6)
    start = models.PositiveIntegerField("بداية التسلسل", default=1)
    reset = models.CharField("إعادة الترقيم", max_length=6, choices=Reset.choices, default=Reset.YEAR)
    per_branch = models.BooleanField("تسلسل مستقل لكل فرع", default=False)

    class Meta:
        ordering = ["code"]
        verbose_name = "تسلسل"
        verbose_name_plural = "تسلسل أرقام المستندات"

    def __str__(self):
        return f"{self.name} ({self.code})"

    def _period(self, now):
        return {"year": f"{now:%Y}", "month": f"{now:%Y-%m}", "never": "-"}[self.reset]

    def format(self, n, now, branch=None):
        return self.pattern.format(prefix=self.prefix, branch=(branch.code if branch else "HQ"), dept=self.dept_code,
                                   year=f"{now:%Y}", month=f"{now:%m}", seq=str(n).zfill(self.digits))

    def preview(self, branch=None):
        now = timezone.localtime()
        c = SequenceCounter.objects.filter(sequence=self, period=self._period(now),
                                           branch=branch if self.per_branch else None).first()
        return self.format((c.last + 1) if c else self.start, now, branch)


class SequenceCounter(models.Model):
    sequence = models.ForeignKey(Sequence, on_delete=models.CASCADE, related_name="counters")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, null=True, blank=True)
    period = models.CharField(max_length=8)
    last = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = [("sequence", "branch", "period")]


class IssuedNumber(models.Model):
    """كل رقم صدر مرة واحدة فقط؛ الرقم الملغى لا يُعاد استخدامه."""
    number = models.CharField(max_length=60, unique=True)
    sequence = models.ForeignKey(Sequence, on_delete=models.PROTECT, related_name="issued")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, null=True, blank=True)
    object_type = models.CharField(max_length=40, blank=True)
    object_id = models.CharField(max_length=40, blank=True)
    issued_at = models.DateTimeField(default=timezone.now)
    cancelled_at = models.DateTimeField(null=True, blank=True)


def next_number(code, branch=None, obj=None):
    """يصرف الرقم التالي بأمان حتى لو قُدمت عدة معاملات في اللحظة نفسها."""
    seq = Sequence.objects.get(code=code)
    use_branch = branch if (seq.per_branch or (branch and branch.own_sequence)) else None
    now = timezone.localtime()
    period = seq._period(now)
    with transaction.atomic():
        counter, _ = SequenceCounter.objects.select_for_update().get_or_create(
            sequence=seq, branch=use_branch, period=period, defaults={"last": seq.start - 1})
        while True:
            counter.last += 1
            number = seq.format(counter.last, now, use_branch or branch)
            if not IssuedNumber.objects.filter(number=number).exists():
                break
        counter.save(update_fields=["last"])
        IssuedNumber.objects.create(number=number, sequence=seq, branch=use_branch,
                                    object_type=obj.__class__.__name__ if obj is not None else "",
                                    object_id=str(getattr(obj, "pk", "") or ""))
    return number


def sha256(data):
    return hashlib.sha256(data).hexdigest()
