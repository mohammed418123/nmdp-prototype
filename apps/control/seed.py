"""البيانات الأولية للإعدادات: الأدوار الأساسية وصلاحياتها، الفرع الرئيسي، تسلسلات المستندات، القوائم المرجعية،
وملفات الموظفين للحسابات القائمة. تُستدعى من ترحيل قاعدة البيانات (فتصل للأجهزة بالتحديث الصغير) ومن البيانات التجريبية.
لا تكتب فوق أي قيمة عدّلها المسؤول."""

from . import catalog
from .perms import SYSTEM_ROLES, role_perms

ROLE_NAMES = {"admin": "مسؤول النظام", "reception": "موظف الاستقبال", "reviewer": "المراجع الفني", "head": "رئيس القسم",
              "committee": "عضو اللجنة الفنية", "dg": "المدير العام", "inspector": "المفتش", "port": "موظف المنفذ",
              "lab": "موظف المختبر", "pv": "اليقظة الدوائية", "finance": "الشؤون المالية", "auditor": "المراجع الداخلي"}

DOC_SEQUENCES = [
    ("TRN", "تصريح نقل أدوية ومستلزمات طبية"), ("TRQ", "طلب تصريح نقل"), ("INS", "محضر زيارة تفتيشية"),
    ("INR", "تقرير تفتيش"), ("ASN", "تكليف مهمة تفتيش"), ("VIO", "محضر ضبط مخالفة"), ("VNT", "إشعار مخالفة"),
    ("FIN", "قرار غرامة"), ("SEZ", "محضر ضبط وتحفظ"), ("DST", "محضر إتلاف"), ("REG", "شهادة تسجيل صنف"),
    ("RNW", "شهادة تجديد تسجيل"), ("CMP", "شهادة تسجيل شركة مصنعة"), ("LIC", "ترخيص منشأة صيدلانية"),
    ("IMP", "إذن استيراد"), ("REL", "إذن إفراج"), ("SMP", "محضر سحب عينة"), ("LAB", "تقرير نتيجة تحليل"),
    ("RCL", "قرار سحب صنف"), ("CIR", "تعميم"), ("CMT", "قرار لجنة التسجيل"), ("MIN", "محضر اجتماع لجنة"),
    ("PRC", "قرار تسعير"), ("INV", "فاتورة رسوم"), ("RCP", "سند قبض"), ("LTR", "خطاب رسمي"), ("MEM", "مذكرة داخلية"),
    ("DLG", "قرار تفويض"), ("DEF", "إشعار استيفاء نواقص"), ("CMR", "رد على شكوى أو تظلم"),
]

REF_SEED = {
    "unit": [("box", "علبة"), ("bottle", "عبوة"), ("carton", "كرتون"), ("strip", "شريط"), ("vial", "فيال"), ("ampoule", "أمبولة"),
             ("tube", "أنبوب"), ("piece", "قطعة"), ("kg", "كيلوغرام")],
    "dosage_form": [("tab", "أقراص"), ("cap", "كبسولات"), ("syr", "شراب"), ("susp", "معلق"), ("inj", "حقن"), ("oint", "مرهم"),
                    ("cream", "كريم"), ("drops", "قطرة"), ("supp", "تحاميل"), ("inh", "بخاخ")],
    "currency": [("YER", "ريال يمني"), ("USD", "دولار أمريكي"), ("SAR", "ريال سعودي")],
    "vehicle_kind": [("truck", "شاحنة"), ("pickup", "سيارة نقل صغيرة (هايلكس)"), ("van", "حافلة نقل مغلقة"),
                     ("reefer", "شاحنة مبردة"), ("car", "سيارة صالون")],
    "transport_mode": [("land", "بري"), ("sea", "بحري"), ("air", "جوي")],
    "permit_kind": [("single", "نقل لمرة واحدة"), ("multi", "نقل متعدد خلال المدة"), ("return", "إرجاع أصناف"),
                    ("transfer", "نقل بين مخازن المنشأة نفسها")],
    "visit_kind": [("routine", "زيارة دورية"), ("licensing", "زيارة ترخيص"), ("complaint", "زيارة شكوى"), ("followup", "زيارة متابعة"),
                   ("campaign", "حملة تفتيشية"), ("recall", "متابعة سحب"), ("sampling", "سحب عينات"), ("storage", "فحص تخزين"),
                   ("port", "تفتيش منفذ"), ("gdp", "فحص ممارسات التوزيع"), ("closure", "تنفيذ إغلاق"), ("reopen", "إعادة فتح")],
    "reject_reason": [("docs", "نقص المستندات"), ("data", "بيانات غير صحيحة"), ("unregistered", "صنف غير مسجل"),
                      ("expired", "صنف منتهي الصلاحية"), ("license", "ترخيص المنشأة غير ساري")],
    "cancel_reason": [("request", "بطلب من صاحب الطلب"), ("error", "خطأ في البيانات"), ("violation", "مخالفة")],
    "suspend_reason": [("leave", "إجازة طويلة"), ("transfer", "نقل من الوظيفة"), ("investigation", "تحقيق إداري"), ("left", "انتهاء الخدمة")],
    "attachment_kind": [("invoice", "فاتورة"), ("packing", "قائمة تعبئة"), ("license", "ترخيص"), ("id", "هوية"), ("other", "أخرى")],
    "job_title": [("pharmacist", "صيدلي"), ("inspector", "مفتش صيدلاني"), ("clerk", "موظف إداري"), ("head", "رئيس قسم"),
                  ("director", "مدير إدارة"), ("accountant", "محاسب")],
    "est_kind": [("pharmacy", "صيدلية"), ("store", "مخزن أدوية"), ("agent", "وكيل"), ("factory", "مصنع"), ("hospital", "مستشفى")],
    "fee_kind": [("register", "رسوم تسجيل"), ("renew", "رسوم تجديد"), ("permit", "رسوم تصريح"), ("analysis", "رسوم تحليل")],
    "committee_kind": [("registration", "لجنة التسجيل"), ("pricing", "لجنة التسعير"), ("destruction", "لجنة الإتلاف")],
    "country": [("YE", "اليمن"), ("SA", "السعودية"), ("EG", "مصر"), ("JO", "الأردن"), ("IN", "الهند"), ("DE", "ألمانيا"), ("TR", "تركيا")],
}


def seed(get):
    Role, RolePerm, Branch, Sequence, RefItem = (get("Role"), get("RolePerm"), get("Branch"), get("Sequence"), get("RefItem"))
    AuthorityProfile, GeneralSettings = get("AuthorityProfile"), get("GeneralSettings")
    for code in SYSTEM_ROLES:
        role, made = Role.objects.get_or_create(code=code, defaults={"name": ROLE_NAMES.get(code, code), "system": True})
        if made:
            RolePerm.objects.bulk_create([RolePerm(role=role, module=m, action=a) for m, a in sorted(role_perms(code))])
    if not AuthorityProfile.objects.exists():
        AuthorityProfile.objects.create(note="القيم الأولية")
    if not GeneralSettings.objects.exists():
        GeneralSettings.objects.create(data={})
    if not Branch.objects.exists():
        Branch.objects.create(code="HQ", name="المركز الرئيسي", name_en="Head Office", kind="hq")
    for code, name in DOC_SEQUENCES:
        Sequence.objects.get_or_create(code=code, defaults={"name": name, "prefix": code})
    for cat, items in REF_SEED.items():
        for i, (c, n) in enumerate(items):
            RefItem.objects.get_or_create(category=cat, code=c, defaults={"name": n, "order": i})


def ensure_employees(get, user_model, profile_model):
    """ملف موظف لكل حساب موظف قائم. البيانات التجريبية تُعطى أرقام قرارات تجريبية واضحة."""
    Employee, Branch = get("Employee"), get("Branch")
    hq = Branch.objects.filter(kind="hq").first()
    facility = {"est_manager", "est_pharmacist", "est_staff"}
    for p in profile_model.objects.all():
        if p.role in facility:
            continue
        emp, made = Employee.objects.get_or_create(user_id=p.user_id, defaults={"branch": hq})
        if made:
            emp.appointment_no = f"تجريبي-{p.user_id}"
            if p.role == "inspector":
                emp.judicial_no = f"ضبطية-تجريبي-{p.user_id}"
            emp.save()
