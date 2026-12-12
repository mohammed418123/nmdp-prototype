from django.contrib.auth.models import User
from django.test import Client

from apps.core.tests import DemoData
from apps.supply.models import InspectionVisit

from .models import ChecklistItem, ChecklistTemplate


def login(n):
    c = Client()
    c.force_login(User.objects.get(username=n))
    return c


class Checklists(DemoData):
    def test_visit_uses_managed_template_and_never_fines_automatically(self):
        v = InspectionVisit.objects.filter(establishment__kind="pharmacy", done_at=None).first()
        t = ChecklistTemplate.for_visit("pharmacy", "")
        ChecklistItem.objects.create(template=t, text="بند جديد من الإعدادات", order=999)
        c = login(v.inspector.username)
        html = c.get(f"/inspector/visit/{v.pk}/").content.decode()
        self.assertIn("بند جديد من الإعدادات", html)
        self.assertIn("اقتراح فقط", html)
        c.post(f"/inspector/visit/{v.pk}/", {"findings": "لا شيء"})  # كل البنود غير متحققة ولا مخالفة مختارة
        v.refresh_from_db()
        self.assertTrue(v.done_at)
        self.assertIsNone(v.violation)
        self.assertIn("بند جديد من الإعدادات", v.checklist)

    def test_only_settings_permission_edits_templates(self):
        t = ChecklistTemplate.objects.first()
        n = t.items.count()
        login("inspector").post(f"/inspection/checklists/{t.pk}/", {"op": "item", "text": "محاولة", "order": 1})
        self.assertEqual(t.items.count(), n)
        login("admin").post(f"/inspection/checklists/{t.pk}/", {"op": "item", "text": "بند من المسؤول", "order": 1, "active": "on"})
        self.assertEqual(t.items.count(), n + 1)
        t.refresh_from_db()
        self.assertEqual(t.version, 2)

    def test_plan_visit_with_detailed_kind(self):
        from apps.control.models import RefItem
        from apps.core.models import Establishment
        k = RefItem.objects.get(category="visit_kind", code="storage")
        ins = User.objects.get(username="inspector")
        login("admin").post("/inspection/visits/", {"establishment": Establishment.objects.first().pk, "inspector": ins.pk,
                                                    "visit_kind": k.pk, "planned_for": "2026-12-20"})
        self.assertTrue(InspectionVisit.objects.filter(visit_kind=k).exists())
        self.assertEqual(RefItem.objects.filter(category="visit_kind").count(), 12)
