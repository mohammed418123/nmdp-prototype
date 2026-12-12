"""إدارة نماذج التفتيش وتخطيط الزيارات."""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.control.models import RefItem
from apps.control.views import need
from apps.control.perms import has_perm
from apps.core.models import Establishment, audit
from apps.supply.models import InspectionVisit

from .forms import ItemForm, TemplateForm
from .models import ChecklistItem, ChecklistTemplate

# نوع الزيارة العام في سجل الزيارات ← الأنواع التفصيلية
GENERAL_KIND = {"licensing": "pre", "routine": "routine", "campaign": "surprise", "followup": "follow", "complaint": "complaint",
                "closure": "follow", "reopen": "follow", "recall": "follow"}


@need("inspection")
def checklists(request):
    can_edit = has_perm(request.user, "inspection", "settings")
    form = TemplateForm(request.POST or None)
    if request.method == "POST":
        if not can_edit:
            messages.error(request, "تعديل نماذج التفتيش ليس من صلاحياتك.")
        elif form.is_valid():
            t = form.save(commit=False)
            t.updated_by = request.user
            t.save()
            audit(request.user, "inspection.template", t, "إنشاء نموذج تفتيش")
            return redirect("inspection:checklist", t.pk)
    return render(request, "inspection/checklists.html", {
        "templates": ChecklistTemplate.objects.all(), "form": form, "can_edit": can_edit,
        "kinds": dict((r.code, r.name) for r in RefItem.of("visit_kind", active=False))})


@need("inspection")
def checklist(request, pk):
    t = get_object_or_404(ChecklistTemplate, pk=pk)
    can_edit = has_perm(request.user, "inspection", "settings")
    form = TemplateForm(instance=t)
    item_form = ItemForm(initial={"order": (t.items.count() + 1) * 10})
    if request.method == "POST":
        if not can_edit:
            messages.error(request, "تعديل نماذج التفتيش ليس من صلاحياتك.")
            return redirect("inspection:checklist", t.pk)
        op = request.POST.get("op")
        if op == "template":
            form = TemplateForm(request.POST, instance=t)
            if form.is_valid():
                form.save()
                _bump(t, request.user, "تعديل بيانات النموذج")
                return redirect("inspection:checklist", t.pk)
        elif op == "item":
            item = get_object_or_404(ChecklistItem, pk=request.POST["item"], template=t) if request.POST.get("item") else None
            item_form = ItemForm(request.POST, instance=item)
            if item_form.is_valid():
                it = item_form.save(commit=False)
                it.template = t
                it.save()
                _bump(t, request.user, f"{'تعديل' if item else 'إضافة'} البند: {it.text}")
                return redirect("inspection:checklist", t.pk)
        elif op == "toggle":
            it = get_object_or_404(ChecklistItem, pk=request.POST["item"], template=t)
            it.active = not it.active
            it.save(update_fields=["active"])
            _bump(t, request.user, f"{'تفعيل' if it.active else 'إيقاف'} البند: {it.text}")
            return redirect("inspection:checklist", t.pk)
    from apps.compliance.models import PenaltyRule
    return render(request, "inspection/checklist.html", {"t": t, "form": form, "item_form": item_form, "can_edit": can_edit,
                                                         "items": t.items.select_related("rule"),
                                                         "rules": PenaltyRule.objects.order_by("regulation", "code")})


def _bump(t, user, what):
    t.version += 1
    t.updated_by, t.updated_at = user, timezone.now()
    t.save(update_fields=["version", "updated_by", "updated_at"])
    audit(user, "inspection.template", t, f"{what} (الإصدار {t.version})")


@need("inspection")
def visits(request):
    """تخطيط الزيارات بالأنواع التفصيلية وإسنادها للمفتشين."""
    User = get_user_model()
    can_plan = has_perm(request.user, "inspection", "create") or has_perm(request.user, "inspection", "review")
    inspectors = User.objects.filter(profile__role="inspector")
    if request.method == "POST" and can_plan:
        est = get_object_or_404(Establishment, pk=request.POST.get("establishment"))
        ins = get_object_or_404(inspectors, pk=request.POST.get("inspector"))
        kind = get_object_or_404(RefItem, category="visit_kind", pk=request.POST.get("visit_kind"))
        when = request.POST.get("planned_for") or timezone.localdate()
        v = InspectionVisit.objects.create(establishment=est, inspector=ins, visit_kind=kind,
                                           kind=GENERAL_KIND.get(kind.code, "routine"), planned_for=when)
        audit(request.user, "inspection.plan", v, f"{kind.name} لـ {est.name} بواسطة {ins.profile.full_name}")
        messages.success(request, f"خُططت {kind.name} لـ {est.name}.")
        return redirect("inspection:visits")
    qs = InspectionVisit.objects.select_related("establishment", "inspector__profile", "visit_kind", "violation").order_by("-planned_for")
    st = request.GET.get("st", "")
    if st == "open":
        qs = qs.filter(done_at=None)
    elif st == "done":
        qs = qs.exclude(done_at=None)
    return render(request, "inspection/visits.html", {
        "visits": qs[:200], "st": st, "can_plan": can_plan, "inspectors": inspectors, "kinds": RefItem.of("visit_kind"),
        "ests": Establishment.objects.order_by("name"), "today": timezone.localdate()})
