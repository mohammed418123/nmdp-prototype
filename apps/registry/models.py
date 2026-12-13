"""السجل الوطني: الشركات المصنعة ومواقعها، المواد الفعالة، المنتجات المسجلة، الأسعار ومعادلة التسعير."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import models
from django.utils import timezone

from apps.core.models import Establishment
from apps.core.rules import arabic_normalize


class Manufacturer(models.Model):
    name = models.CharField("الشركة", max_length=160)
    country = models.CharField("البلد", max_length=80)
    agent = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="principals",
                              verbose_name="الوكيل المعتمد")
    # لائحة 333 م16: تسجيل الشركة صالح خمس سنوات ويُجدد خلال ستين يومًا من انتهائه
    registered_on = models.DateField("تاريخ تسجيل الشركة", null=True, blank=True)
    registration_expiry = models.DateField("انتهاء تسجيل الشركة", null=True, blank=True)

    class Meta:
        verbose_name = "شركة مصنعة"
        verbose_name_plural = "الشركات المصنعة"

    def __str__(self):
        return f"{self.name} — {self.country}"


class ManufacturingSite(models.Model):
    """MFR-02: موقع التصنيع كيان مستقل يُسجَّل المنتج عليه."""

    manufacturer = models.ForeignKey(Manufacturer, on_delete=models.CASCADE, related_name="sites")
    name = models.CharField("الموقع", max_length=160)
    city = models.CharField("المدينة", max_length=80)
    gmp_expiry = models.DateField("انتهاء شهادة GMP")

    class Meta:
        verbose_name = "موقع تصنيع"
        verbose_name_plural = "مواقع التصنيع"

    @property
    def gmp_valid(self):
        return self.gmp_expiry >= timezone.localdate()

    def __str__(self):
        return f"{self.manufacturer.name} — {self.city}"


class ActiveSubstance(models.Model):
    class Control(models.TextChoices):
        NORMAL = "normal", "عادي"
        NARCOTIC = "narcotic", "مخدر"
        PSYCHOTROPIC = "psychotropic", "مؤثر عقلي"

    name = models.CharField("الاسم العلمي", max_length=120, unique=True)
    atc = models.CharField("رمز ATC", max_length=10, blank=True)
    control = models.CharField("التصنيف الرقابي", max_length=20, choices=Control.choices, default=Control.NORMAL)

    class Meta:
        verbose_name = "مادة فعالة"
        verbose_name_plural = "المواد الفعالة"

    def __str__(self):
        return self.name


class Product(models.Model):
    class Status(models.TextChoices):
        UNDER_REVIEW = "under_review", "قيد التسجيل"
        REGISTERED = "registered", "مسجل"
        SUSPENDED = "suspended", "معلّق"
        CANCELLED = "cancelled", "ملغى"

    class Dispense(models.TextChoices):
        OTC = "otc", "دون وصفة"
        RX = "rx", "بوصفة"
        CONTROLLED = "controlled", "خاضع للرقابة"
        HOSPITAL = "hospital", "مستشفيات فقط"

    reg_no = models.CharField("رقم التسجيل", max_length=30, unique=True, null=True, blank=True)
    trade_name = models.CharField("الاسم التجاري", max_length=160)
    substance = models.ForeignKey(ActiveSubstance, on_delete=models.PROTECT, verbose_name="المادة الفعالة")
    strength = models.CharField("التركيز", max_length=60)
    form = models.CharField("الشكل الصيدلاني", max_length=60)
    pack = models.CharField("العبوة", max_length=80)
    gtin = models.CharField("GTIN", max_length=14, unique=True, null=True, blank=True)
    site = models.ForeignKey(ManufacturingSite, on_delete=models.PROTECT, verbose_name="موقع التصنيع")
    agent = models.ForeignKey(Establishment, on_delete=models.PROTECT, related_name="products", verbose_name="الوكيل")
    dispense = models.CharField("فئة الصرف", max_length=20, choices=Dispense.choices, default=Dispense.RX)
    shelf_life_months = models.PositiveSmallIntegerField("العمر الافتراضي (شهور)", default=36)
    storage = models.CharField("ظروف الحفظ", max_length=120, default="أقل من 25 درجة مئوية")
    status = models.CharField("الحالة", max_length=20, choices=Status.choices, default=Status.UNDER_REVIEW)
    renewal_date = models.DateField("تاريخ التجديد", null=True, blank=True)
    registered_on = models.DateField("تاريخ التسجيل", null=True, blank=True)
    essential = models.BooleanField("في القائمة الوطنية للأدوية الأساسية", default=False)
    strategic = models.BooleanField("ضمن المخزون الاستراتيجي", default=False)
    search_text = models.TextField(editable=False, blank=True)

    class Meta:
        verbose_name = "منتج مسجل"
        verbose_name_plural = "المنتجات المسجلة"
        ordering = ["trade_name"]

    def save(self, *args, **kwargs):
        self.search_text = arabic_normalize(
            " ".join(filter(None, [self.trade_name, self.substance.name, self.strength, self.reg_no or "", self.gtin or ""]))
        )
        super().save(*args, **kwargs)

    @property
    def current_price(self):
        return self.prices.filter(effective_from__lte=timezone.localdate()).order_by("-effective_from", "-id").first()

    @property
    def is_registered(self):
        return self.status == self.Status.REGISTERED

    def __str__(self):
        return f"{self.trade_name} {self.strength}"


class PricingFormula(models.Model):
    """PRC-02/PRC-03: معادلة تسعير برقم قرار وتاريخ نفاذ، لا تُطبَّق بأثر رجعي."""

    decision_no = models.CharField("رقم القرار", max_length=40)
    effective_from = models.DateField("تاريخ النفاذ")
    fx_rate = models.DecimalField("سعر الصرف المعتمد (ريال لكل دولار)", max_digits=10, decimal_places=2)
    freight_pct = models.DecimalField("الشحن %", max_digits=5, decimal_places=2)
    customs_pct = models.DecimalField("الجمارك %", max_digits=5, decimal_places=2)
    importer_margin_pct = models.DecimalField("هامش المستورد %", max_digits=5, decimal_places=2)
    pharmacist_margin_pct = models.DecimalField("هامش الصيدلي %", max_digits=5, decimal_places=2)

    class Meta:
        verbose_name = "معادلة تسعير"
        verbose_name_plural = "معادلات التسعير"
        ordering = ["-effective_from"]

    @classmethod
    def current(cls, on=None):
        return cls.objects.filter(effective_from__lte=on or timezone.localdate()).order_by("-effective_from").first()

    def compute(self, cif_usd):
        cif = Decimal(str(cif_usd)) * self.fx_rate
        landed = cif * (1 + self.freight_pct / 100) * (1 + self.customs_pct / 100)
        pharmacist = landed * (1 + self.importer_margin_pct / 100)
        public = pharmacist * (1 + self.pharmacist_margin_pct / 100)
        r = lambda x: int(x.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return {"cif_local": r(cif), "landed": r(landed), "pharmacist": r(pharmacist), "public": r(public)}


class Price(models.Model):
    """PRC-06: تاريخ كامل لأسعار كل منتج."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="prices")
    cif_usd = models.DecimalField("سعر المصنع CIF بالدولار", max_digits=10, decimal_places=2)
    pharmacist_price = models.PositiveIntegerField("سعر الصيدلي")
    public_price = models.PositiveIntegerField("سعر الجمهور")
    decision_no = models.CharField("رقم القرار", max_length=40)
    effective_from = models.DateField("تاريخ النفاذ")

    class Meta:
        verbose_name = "سعر"
        verbose_name_plural = "الأسعار"
        ordering = ["-effective_from"]


class ReferenceEntry(models.Model):
    """Imported commercial reference only; never constitutes regulatory registration."""
    category = models.CharField(max_length=24)
    source_code = models.CharField(max_length=160)
    label = models.CharField(max_length=500)
    values = models.JSONField(default=list)
    search_text = models.TextField(blank=True)

    class Meta:
        ordering = ["label", "source_code"]
        constraints = [models.UniqueConstraint(fields=["category", "source_code"], name="registry_ref_category_code")]
        indexes = [models.Index(fields=["category", "label"], name="registry_ref_cat_label")]


class ReferenceSyncState(models.Model):
    """One local state row, separate from regulatory records."""
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    remote_digest = models.CharField(max_length=64, blank=True, default="")
    dirty = models.BooleanField(default=False)
    last_synced = models.DateTimeField(null=True, blank=True)
    last_checked = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=200, blank=True, default="")
