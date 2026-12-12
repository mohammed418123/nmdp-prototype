"""فهرس وحدات النظام وأنواع الصلاحيات.

كل شاشة في النظام تتبع وحدة. الصلاحية = (الوحدة، العملية). مصفوفة الصلاحيات تُبنى من هذا
الفهرس، فإضافة وحدة جديدة هنا تظهرها في المصفوفة دون تعديل الشاشات.
"""

ACTIONS = [
    ("view", "عرض"), ("create", "إنشاء"), ("edit", "تعديل"), ("delete_draft", "حذف المسودات"),
    ("submit", "تقديم"), ("receive", "استلام"), ("refer", "إحالة"), ("review", "مراجعة"),
    ("check", "تدقيق"), ("approve", "اعتماد"), ("reject", "رفض"), ("return", "إرجاع للاستكمال"),
    ("sign", "توقيع"), ("print", "طباعة"), ("export", "تصدير"), ("import", "استيراد"),
    ("cancel", "إلغاء"), ("reopen", "إعادة فتح"), ("archive", "أرشفة"), ("confidential", "البيانات السرية"),
    ("settings", "تعديل الإعدادات"), ("users", "إدارة المستخدمين"), ("templates", "إدارة القوالب"),
    ("fees", "إدارة الرسوم"), ("legislation", "إدارة التشريعات"), ("delegations", "إدارة التفويضات"),
]
ACTION_NAMES = dict(ACTIONS)

_WORK = ["view", "create", "edit", "delete_draft", "submit", "receive", "refer", "review", "check", "approve",
         "reject", "return", "sign", "print", "export", "import", "cancel", "reopen", "archive", "confidential"]
_READ = ["view", "print", "export"]

# (الرمز، الاسم، المجموعة، أسماء الشاشات التابعة، العمليات المتاحة)
MODULES = [
    ("inbox", "الطلبات والمعاملات", "الطلبات والتسجيل", ("inbox", "staff_app"), _WORK + ["fees"]),
    ("committee", "لجنة التسجيل", "الطلبات والتسجيل", ("committee", "committee_add"), ["view", "create", "review", "approve", "reject", "sign", "print", "export"]),
    ("registry", "السجل الوطني", "الطلبات والتسجيل", ("registry", "product", "batch", "establishment", "statement", "appoint"), ["view", "create", "edit", "approve", "cancel", "print", "export", "import", "confidential"]),
    ("pricing", "التسعير", "الطلبات والتسجيل", ("pricing",), ["view", "create", "edit", "approve", "print", "export", "fees"]),
    ("renewals", "التجديد والإلغاء", "الطلبات والتسجيل", ("renewals",), ["view", "review", "approve", "cancel", "print", "export"]),
    ("port", "المنافذ والشحنات", "الاستيراد والجودة", ("port", "shipment", "shipment_new"), ["view", "create", "edit", "receive", "review", "approve", "reject", "print", "export"]),
    ("lab", "المختبر", "الاستيراد والجودة", ("lab", "sample"), ["view", "create", "edit", "review", "approve", "reject", "print", "export"]),
    ("recalls", "قرارات السحب", "الاستيراد والجودة", ("recalls", "recall"), ["view", "create", "approve", "cancel", "print", "export"]),
    ("reports", "اليقظة الدوائية", "الاستيراد والجودة", ("reports",), ["view", "review", "refer", "archive", "export", "confidential"]),
    ("permits", "تصاريح النقل", "الاستيراد والجودة", ("permits", "permit", "permit_new", "permit_doc", "permit_items", "permit_verify_staff"), _WORK),
    ("inspection", "الرقابة والتفتيش", "الرقابة والإنفاذ", ("inspector", "visit", "seize", "visits", "visit_form", "checklists", "checklist"), ["view", "create", "edit", "submit", "review", "approve", "sign", "print", "export", "settings"]),
    ("penalties", "المخالفات والغرامات", "الرقابة والإنفاذ", ("penalties",), ["view", "create", "review", "approve", "cancel", "print", "export", "legislation", "fees"]),
    ("seizures", "الضبط والإتلاف", "الرقابة والإنفاذ", ("seizures", "seizure", "destruction"), ["view", "create", "edit", "approve", "sign", "print", "export"]),
    ("complaints", "الشكاوى والتظلمات", "الرقابة والإنفاذ", ("complaints",), ["view", "receive", "refer", "review", "approve", "reject", "export"]),
    ("documents", "النماذج والمستندات الرسمية", "التقارير والإدارة", ("templates", "doc_type", "preview", "issued", "issued_doc", "issued_file"), ["view", "create", "edit", "approve", "cancel", "print", "export", "import", "templates", "archive"]),
    ("dashboard", "اللوحات والمؤشرات", "التقارير والإدارة", ("dashboard",), _READ),
    ("audit", "سجل التدقيق", "التقارير والإدارة", ("audit",), _READ),
    ("settings", "إعدادات الهيئة والنظام", "إدارة النظام", ("control", "authority", "branches", "branch", "departments", "general", "holidays", "setup", "admin_home", "backups"), ["view", "edit", "settings"]),
    ("users", "المستخدمون", "إدارة النظام", ("users", "user", "user_new", "user_effective", "sessions"), ["view", "create", "edit", "export", "users", "confidential"]),
    ("roles", "الأدوار والصلاحيات", "إدارة النظام", ("roles", "role", "matrix"), ["view", "create", "edit", "users"]),
    ("delegations", "التفويضات", "إدارة النظام", ("delegations",), ["view", "create", "cancel", "delegations"]),
    ("refdata", "البيانات المرجعية", "إدارة النظام", ("refdata", "refcat"), ["view", "create", "edit", "import", "export", "settings"]),
    ("sequences", "تسلسل الأرقام", "إدارة النظام", ("sequences",), ["view", "edit", "settings"]),
]
MODULE_NAMES = {m[0]: m[1] for m in MODULES}
MODULE_ACTIONS = {m[0]: m[4] for m in MODULES}
SCREEN_MODULE = {screen: m[0] for m in MODULES for screen in m[3]}

# الصلاحيات الحساسة قانونًا: لا تُمنح إلا مستندة إلى قرار تعيين أو تكليف أو تفويض أو صفة ضبطية.
SENSITIVE_ACTIONS = {"approve", "sign", "confidential", "users", "delegations", "legislation", "fees"}
# صلاحيات لا تكون إلا لمن له صفة الضبطية القضائية أو تكليف تفتيش (اللائحة الضبطية 3/2014)
JUDICIAL = {("inspection", "create"), ("inspection", "submit"), ("inspection", "sign"),
            ("seizures", "create"), ("seizures", "sign")}
# صلاحيات لا تُفوَّض لغير صاحبها (تبقى لمن صدر له القرار)
NOT_DELEGABLE = JUDICIAL | {("users", "users"), ("roles", "users")}


def is_sensitive(module, action):
    return action in SENSITIVE_ACTIONS or (module, action) in JUDICIAL


BASIS_TYPES = [
    ("none", "دون قرار"), ("appointment", "قرار تعيين"), ("assignment", "قرار تكليف"),
    ("delegation", "قرار تفويض"), ("judicial", "قرار منح صفة الضبطية القضائية"),
]


def basis_ok(module, action, basis_type):
    """هل يكفي هذا السند لمنح الصلاحية؟ يرجع (True, "") أو (False, السبب)."""
    if (module, action) in JUDICIAL and basis_type not in ("judicial", "assignment"):
        return False, (f"«{ACTION_NAMES[action]}» في {MODULE_NAMES[module]} تتطلب صفة الضبطية القضائية أو تكليف تفتيش "
                       "(اللائحة الضبطية للرقابة والتفتيش 3/2014)")
    if is_sensitive(module, action) and basis_type == "none":
        return False, f"«{ACTION_NAMES[action]}» في {MODULE_NAMES[module]} صلاحية حساسة تحتاج قرار تعيين أو تكليف أو تفويض"
    return True, ""


SCOPES = [
    ("own", "معاملاته الشخصية فقط"), ("assigned", "المعاملات المسندة إليه"), ("section", "معاملات قسمه"),
    ("department", "معاملات إدارته"), ("branch", "معاملات فرعه"), ("governorate", "معاملات محافظته"),
    ("branches", "مجموعة فروع محددة"), ("all", "جميع المعاملات وفق الاختصاص"),
]
SCOPE_RANK = {s: i for i, (s, _) in enumerate(SCOPES)}

# البيانات المرجعية: الرمز، الاسم
REF_CATEGORIES = [
    ("district", "المديريات"), ("country", "الدول"), ("currency", "العملات"), ("unit", "وحدات القياس"),
    ("pack", "أنواع العبوات"), ("dosage_form", "الأشكال الصيدلانية"), ("drug_class", "التصنيفات الدوائية"),
    ("est_kind", "أنواع المنشآت"), ("license_kind", "أنواع التراخيص"), ("permit_kind", "أنواع التصاريح"),
    ("violation_kind", "أنواع المخالفات"), ("reject_reason", "أسباب الرفض"), ("cancel_reason", "أسباب الإلغاء"),
    ("suspend_reason", "أسباب الإيقاف"), ("attachment_kind", "أنواع المرفقات"), ("visit_kind", "أنواع الزيارات"),
    ("vehicle_kind", "أنواع المركبات"), ("transport_mode", "وسائل النقل"), ("committee_kind", "أنواع اللجان"),
    ("job_title", "المسميات الوظيفية"), ("fee_kind", "أنواع الرسوم"), ("doc_kind", "أنواع المستندات"),
]
REF_NAMES = dict(REF_CATEGORIES)
