"""Distinct document letterhead profiles for the local training system.

The authority logo and the reference Republic emblem are independent
assets. All resulting documents remain explicitly marked simulations;
no signature or seal is generated.
"""
from .identity import republic_symbol

PROFILES = {
    "sale": ("تصاريح النقل", "republic"),
    "return": ("تصاريح رجوع البضاعة", "republic"),
    "request": ("طلبات النقل", "authority"),
    "arrival": ("محاضر الاستلام", "authority"),
    "inspection": ("الرقابة والتفتيش", "authority"),
    "seizure": ("محاضر الضبط", "authority"),
    "destruction": ("محاضر الإتلاف", "authority"),
    "recall": ("تعاميم السحب", "authority"),
    "letter": ("المراسلات بين الفروع", "republic"),
    "note": ("المذكرات الداخلية", "authority"),
    "close": ("قرارات الإغلاق", "republic"),
    "open": ("قرارات إعادة الفتح", "republic"),
    "product": ("شهادات تسجيل الأدوية", "authority"),
    "license": ("تراخيص المنشآت", "republic"),
    "price": ("قرارات الأسعار", "authority"),
    "import": ("أذونات الاستيراد", "republic"),
    "release": ("أذونات الفسح", "republic"),
}


def profile(kind):
    label, identity = PROFILES.get(kind, ("وثائق الهيئة", "authority"))
    return {"profile_label": label, "profile_identity": identity,
            "profile_mark": "ترويسة الجمهورية – محاكاة" if identity == "republic" else "ترويسة الهيئة – محاكاة"}


def with_profile(heading, kind):
    details = profile(kind)
    logo = republic_symbol() if details["profile_identity"] == "republic" else heading.get("logo", "")
    return {**heading, **details, "logo": logo,
            "logo_label": "شعار الجمهورية" if details["profile_identity"] == "republic" else "شعار الهيئة"}

