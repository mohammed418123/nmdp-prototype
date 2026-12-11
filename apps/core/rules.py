"""استثناء موحد لقواعد العمل الإلزامية (BR-01 إلى BR-14).

كل قاعدة تُرفع بنفس الاستثناء ومعها رمزها ورسالة عربية، فتعرضها البوابات
والواجهات البرمجية للمستخدم كما هي.
"""


class RuleViolation(Exception):
    def __init__(self, code, message):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def arabic_normalize(text):
    """بحث يتجاهل الهمزات والتشكيل والتاء المربوطة والألف المقصورة (NFR-10)."""
    import re

    if not text:
        return ""
    text = re.sub(r"[ً-ْـ]", "", text)  # التشكيل والتطويل
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"), ("ة", "ه"), ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي")):
        text = text.replace(a, b)
    return text.strip().lower()
