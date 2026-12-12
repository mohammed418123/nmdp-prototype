"""نماذج التفتيش: قوائم فحص تديرها الهيئة من الإعدادات، تختلف بنوع المنشأة ونوع الزيارة.

المخالفة المقترحة لكل بند اقتراح يراه المفتش فقط؛ لا تصدر غرامة إلا باختياره وتأكيده.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import Establishment


class ChecklistTemplate(models.Model):
    name = models.CharField("اسم النموذج", max_length=160)
    est_kinds = models.JSONField("أنواع المنشآت", default=list, blank=True,
                                 help_text="فارغ = كل الأنواع")
    visit_kinds = models.JSONField("أنواع الزيارات", default=list, blank=True, help_text="فارغ = كل الزيارات")
    version = models.PositiveIntegerField("الإصدار", default=1)
    active = models.BooleanField("مفعل", default=True)
    notes = models.TextField("تعليمات للمفتش", blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["name"]
        verbose_name = "نموذج تفتيش"

    def __str__(self):
        return self.name

    def est_kind_names(self):
        d = dict(Establishment.Kind.choices)
        return "، ".join(d.get(k, k) for k in self.est_kinds) or "كل المنشآت"

    @classmethod
    def for_visit(cls, est_kind, visit_kind):
        best = None
        for t in cls.objects.filter(active=True):
            if t.est_kinds and est_kind not in t.est_kinds:
                continue
            if t.visit_kinds and visit_kind not in t.visit_kinds:
                continue
            score = bool(t.est_kinds) + bool(t.visit_kinds)
            if best is None or score > best[0]:
                best = (score, t)
        return best[1] if best else None


class ChecklistItem(models.Model):
    template = models.ForeignKey(ChecklistTemplate, on_delete=models.CASCADE, related_name="items")
    section = models.CharField("القسم", max_length=80, blank=True)
    text = models.CharField("البند", max_length=250)
    legal_ref = models.CharField("المرجع القانوني", max_length=120, blank=True)
    critical = models.BooleanField("بند جوهري", default=False)
    rule = models.ForeignKey("compliance.PenaltyRule", on_delete=models.SET_NULL, null=True, blank=True,
                             verbose_name="المخالفة المقترحة عند عدم التحقق")
    order = models.PositiveIntegerField("الترتيب", default=0)
    active = models.BooleanField("مفعل", default=True)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.text
