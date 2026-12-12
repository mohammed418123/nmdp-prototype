from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.models import audit
from .models import Branch, BranchMessage
from .service import grants


class MessageForm(forms.ModelForm):
    class Meta:
        model = BranchMessage
        fields = ["sender", "recipient", "subject", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, senders, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sender"].queryset = senders
        self.fields["recipient"].queryset = Branch.objects.all()
        self.fields["recipient"].empty_label = "ملاحظة داخلية للفرع"

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("sender") and cleaned.get("sender") == cleaned.get("recipient"):
            self.add_error("recipient", "اختر فرعًا آخر أو اتركه كملاحظة داخلية")
        return cleaned


@login_required
@transaction.atomic
def branch_operations(request):
    user = request.user
    admin = user.is_active and user.is_superuser
    scope = grants(user)
    branches = Branch.objects.all() if admin else Branch.objects.filter(pk__in=scope.values("branch_id"))
    if not admin and not branches.exists():
        raise PermissionDenied
    senders = branches if admin else branches.filter(pk__in=scope.filter(Q(create=True) | Q(review=True) | Q(approve=True) | Q(dispatch=True) | Q(revoke=True)).values("branch_id"))
    form = MessageForm(request.POST if request.method == "POST" and request.POST.get("action") == "send" else None, senders=senders)
    if request.method == "POST":
        action = request.POST.get("action")
        if action in ("close", "open"):
            if not admin:
                raise PermissionDenied
            branch = get_object_or_404(Branch.objects.select_for_update(), pk=request.POST.get("branch"))
            reason = request.POST.get("reason", "").strip()
            if not reason or len(reason) > 5000:
                messages.error(request, "أدخل سبب الإغلاق أو إعادة الفتح (حتى 5000 حرف)")
            elif branch.is_closed == (action == "close"):
                messages.error(request, "لم تتغير حالة الفرع")
            else:
                branch.is_closed = action == "close"
                branch.closure_reason = reason if branch.is_closed else ""
                branch.closed_at = timezone.now() if branch.is_closed else None
                branch.closed_by = user if branch.is_closed else None
                branch.save(update_fields=["is_closed", "closure_reason", "closed_at", "closed_by"])
                audit(user, "إغلاق فرع" if branch.is_closed else "إعادة فتح فرع", branch, reason)
                messages.success(request, "حُفظت حالة الفرع")
            return redirect("branch_operations")
        elif action == "send":
            if not senders.exists():
                raise PermissionDenied
            if form.is_valid():
                item = form.save(commit=False)
                item.author = user
                item.save()
                audit(user, "إرسال مراسلة بين الفروع" if item.recipient else "إضافة ملاحظة فرع", item, item.subject)
                messages.success(request, "حُفظت المراسلة" if item.recipient else "حُفظت الملاحظة")
                return redirect("branch_operations")
        else:
            raise PermissionDenied
    mailbox = BranchMessage.objects.select_related("sender", "recipient", "author")
    if not admin:
        mailbox = mailbox.filter(Q(sender__in=branches) | Q(recipient__in=branches))
    return render(request, "controls/branches.html", dict(branches=branches, branch_admin=admin, form=form, can_send=senders.exists(), mailbox=mailbox[:200]))
