"""أنواع المستندات الرسمية وحقولها الأولية. كلها قابلة للتعديل من «النماذج والمستندات الرسمية»."""

COMMON_SIGN = "#توقيع\nالمختص|\n{{branch.signatory_title}}|branch.signatory_name"

TYPES = [
    # code, name, module, builtin, fields_hint
    ("TRN", "تصريح نقل أدوية ومستلزمات طبية", "documents", "transport_permit", ""),
    ("TRQ", "طلب تصريح نقل", "documents", "", "المنشأة الطالبة|sender.name\nالمرسل إليه|receiver.name\nمن|permit.from_place\nإلى|permit.to_place\n"
     "عدد الأصناف|permit.items_count\nإجمالي الكمية|permit.total_qty\n#جدول\nم|item.n|0.6\nالاسم التجاري|item.trade_name|3\nالتشغيلة|item.batch|1.5\n"
     "الانتهاء|item.exp_date|1.5\nالكمية|item.total|1\n" + COMMON_SIGN),
    ("INS", "محضر زيارة تفتيشية", "inspection", "", "المنشأة|establishment.name\nنوع الزيارة|visit.kind\nتاريخ الزيارة|visit.date\nالمفتشون|visit.inspectors\n"
     "رقم التكليف|visit.assignment_no\nالنتيجة العامة|visit.result\n#جدول\nم|item.n|0.6\nبند الفحص|item.text|5\nالنتيجة|item.result|1.5\nملاحظة|item.note|3\n"
     "#نص\nالتوصيات: {{visit.recommendations}}\nمهلة التصحيح: {{visit.correction_days}} يومًا.\n#توقيع\nالمفتش|visit.inspector_name\nممثل المنشأة|visit.rep_name"),
    ("INR", "تقرير تفتيش", "inspection", "", "المنشأة|establishment.name\nتاريخ الزيارة|visit.date\nالنتيجة|visit.result\n" + COMMON_SIGN),
    ("ASN", "تكليف مهمة تفتيش", "inspection", "", "المكلفون|visit.inspectors\nالمنشأة أو المنطقة|establishment.name\nنوع المهمة|visit.kind\nمن|visit.date\n" + COMMON_SIGN),
    ("VIO", "محضر ضبط مخالفة", "penalties", "", "المنشأة|establishment.name\nالمخالفة|violation.text\nالسند القانوني|violation.legal_ref\nتاريخ الضبط|violation.date\n"
     "#توقيع\nمأمور الضبط|violation.officer\nممثل المنشأة|violation.rep_name"),
    ("VNT", "إشعار مخالفة", "penalties", "", "المنشأة|establishment.name\nالمخالفة|violation.text\nالسند القانوني|violation.legal_ref\n" + COMMON_SIGN),
    ("FIN", "قرار غرامة", "penalties", "", "المنشأة|establishment.name\nالمخالفة|violation.text\nالسند القانوني|violation.legal_ref\nمبلغ الغرامة|violation.amount\n" + COMMON_SIGN),
    ("SEZ", "محضر ضبط وتحفظ", "seizures", "", "المنشأة|establishment.name\nسبب الضبط|seizure.reason\n#جدول\nم|item.n|0.6\nالصنف|item.trade_name|3\nالتشغيلة|item.batch|1.5\nالكمية|item.qty|1\n"
     "#توقيع\nمأمور الضبط|seizure.officer\nممثل المنشأة|seizure.rep_name"),
    ("DST", "محضر إتلاف", "seizures", "", "مكان الإتلاف|seizure.place\nطريقة الإتلاف|seizure.method\n#جدول\nم|item.n|0.6\nالصنف|item.trade_name|3\nالكمية|item.qty|1\n" + COMMON_SIGN),
    ("REG", "شهادة تسجيل صنف", "registry", "", "الاسم التجاري|product.trade_name\nالاسم العلمي|product.generic_name\nالشركة المصنعة|product.manufacturer\nرقم التسجيل|product.reg_no\n"
     "تاريخ التسجيل|product.registered_on\nينتهي في|product.expires_on\n" + COMMON_SIGN),
    ("RNW", "شهادة تجديد تسجيل", "renewals", "", "الصنف|product.trade_name\nرقم التسجيل|product.reg_no\nيسري حتى|product.expires_on\n" + COMMON_SIGN),
    ("CMP", "شهادة تسجيل شركة مصنعة", "registry", "", "الشركة|application.company\nالبلد|application.country\n" + COMMON_SIGN),
    ("LIC", "ترخيص منشأة صيدلانية", "registry", "", "المنشأة|establishment.name\nالنوع|establishment.kind\nالمحافظة|establishment.governorate\nالصيدلي المسؤول|establishment.pharmacist\n" + COMMON_SIGN),
    ("IMP", "إذن استيراد", "port", "", "المستورد|shipment.importer\nالمنفذ|shipment.port\n#جدول\nم|item.n|0.6\nالصنف|item.trade_name|3\nالتشغيلة|item.batch|1.5\nالكمية|item.qty|1\n" + COMMON_SIGN),
    ("REL", "إذن إفراج", "port", "", "المستورد|shipment.importer\nالمنفذ|shipment.port\nرقم الشحنة|shipment.number\n" + COMMON_SIGN),
    ("SMP", "محضر سحب عينة", "lab", "", "الصنف|sample.product\nالتشغيلة|sample.batch\nالكمية المسحوبة|sample.qty\nمكان السحب|sample.place\n" + COMMON_SIGN),
    ("LAB", "تقرير نتيجة تحليل", "lab", "", "الصنف|sample.product\nالتشغيلة|sample.batch\nالنتيجة|sample.result\n" + COMMON_SIGN),
    ("RCL", "قرار سحب صنف", "recalls", "", "الصنف|recall.product\nالتشغيلات|recall.batches\nدرجة السحب|recall.level\nالسبب|recall.reason\n" + COMMON_SIGN),
    ("CIR", "تعميم", "documents", "", "إلى|decision.to\nالموضوع|decision.subject\n#نص\n{{decision.text}}\n" + COMMON_SIGN),
    ("CMT", "قرار لجنة التسجيل", "committee", "", "الطلب|application.number\nالقرار|decision.text\n" + COMMON_SIGN),
    ("MIN", "محضر اجتماع لجنة", "committee", "", "اللجنة|decision.committee\nالتاريخ|decision.date\nالحضور|decision.members\n#نص\n{{decision.text}}\n" + COMMON_SIGN),
    ("PRC", "قرار تسعير", "pricing", "", "الصنف|product.trade_name\nالسعر المعتمد|product.price\n" + COMMON_SIGN),
    ("INV", "فاتورة رسوم", "inbox", "", "الجهة|application.applicant\nالخدمة|application.service\nالمبلغ|application.fee\n" + COMMON_SIGN),
    ("RCP", "سند قبض", "inbox", "", "استلمنا من|application.applicant\nمبلغ|application.fee\nوذلك عن|application.service\n" + COMMON_SIGN),
    ("LTR", "خطاب رسمي", "documents", "", "إلى|decision.to\nالموضوع|decision.subject\n#نص\n{{decision.text}}\n" + COMMON_SIGN),
    ("MEM", "مذكرة داخلية", "documents", "", "إلى|decision.to\nالموضوع|decision.subject\n#نص\n{{decision.text}}\n" + COMMON_SIGN),
    ("DLG", "قرار تفويض", "delegations", "", "المفوِّض|decision.from\nالمفوَّض إليه|decision.to\nمن|decision.starts\nإلى|decision.ends\n" + COMMON_SIGN),
    ("DEF", "إشعار استيفاء نواقص", "inbox", "", "الطلب|application.number\nالنواقص|application.missing\nالمهلة|application.deadline\n" + COMMON_SIGN),
    ("CMR", "رد على شكوى أو تظلم", "complaints", "", "مقدم الشكوى|decision.to\nالموضوع|decision.subject\n#نص\n{{decision.text}}\n" + COMMON_SIGN),
]


def seed(DocType):
    for i, (code, name, module, builtin, spec) in enumerate(TYPES):
        DocType.objects.get_or_create(code=code, defaults={"name": name, "module": module, "sequence": code, "builtin": builtin,
                                                           "fields_hint": spec, "order": i})
