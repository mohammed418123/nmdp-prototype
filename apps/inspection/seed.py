"""النماذج الأولية من قوائم الفحص التي كانت ثابتة في الكود، لتصبح قابلة للتعديل من الإعدادات."""

SUGGEST = {"الأسعار المعروضة مطابقة": "I28-03", "تسجيل الحرارة والرطوبة يومي": "I28-05", "ثلاجة الأدوية بين 2 و8 درجات": "I28-13",
           "الترخيص معلّق في مكان ظاهر": None}
NAMES = {"pharmacy": "نموذج تفتيش الصيدليات", "warehouse": "نموذج تفتيش مخازن الأدوية", "agent": "نموذج تفتيش الوكلاء",
         "importer": "نموذج تفتيش المستوردين", "manufacturer": "نموذج تفتيش المصانع"}


def seed(Template, Item, Rule):
    from apps.supply.services import INSPECTION_CHECKLIST
    if Template.objects.exists():
        return
    rules = {r.code: r for r in Rule.objects.all()}
    for kind, items in INSPECTION_CHECKLIST.items():
        t = Template.objects.create(name=NAMES.get(kind, kind), est_kinds=[kind])
        for i, text in enumerate(items, 1):
            code = SUGGEST.get(text)
            Item.objects.create(template=t, text=text, order=i * 10, rule=rules.get(code) if code else None,
                                critical=text.startswith("الصيدلي المسؤول") or "منتهية" in text)
