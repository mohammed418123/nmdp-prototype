from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.core.models import audit
from .models import Branch, BranchMessage, Office
from .header_profiles import with_profile


def letterhead(branch):
    o = Office.objects.filter(pk=1).first() or Office()
    return dict(
        name=o.name,
        ministry=o.ministry,
        logo=o.logo,
        address=o.address,
        phone=o.phone,
        email=o.email,
        branch=branch.name,
        location=branch.address,
        direct=branch.phone,
        footer=o.footer,
    )


from .service import grants


class MessageForm(forms.ModelForm):
    class Meta:
        model = BranchMessage
        fields = ["sender", "recipient", "subject", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, senders, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["sender"].queryset = senders
        self.fields["recipient"].queryset = Branch.objects.order_by("area__name","name")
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
    branches = (
        Branch.objects.all()
        if admin
        else Branch.objects.filter(pk__in=scope.values("branch_id"))
    )
    branches = branches.select_related("area").order_by("area__name","name")
    if not admin and not branches.exists():
        raise PermissionDenied
    senders = (
        branches
        if admin
        else branches.filter(
            pk__in=scope.filter(
                Q(create=True)
                | Q(review=True)
                | Q(approve=True)
                | Q(dispatch=True)
                | Q(revoke=True)
            ).values("branch_id")
        )
    )
    form = MessageForm(
        (
            request.POST
            if request.method == "POST" and request.POST.get("action") == "send"
            else None
        ),
        senders=senders,
    )
    if request.method == "POST" and not (request.GET.get("letter") and request.GET.get("format") == "pdf"):
        action = request.POST.get("action")
        if action == "identity":
            if not admin:
                raise PermissionDenied
            branch = get_object_or_404(Branch.objects.select_for_update(), pk=request.POST.get("branch"))
            address = request.POST.get("address", "").strip()
            phone = request.POST.get("phone", "").strip()
            if not address or len(address) > 180 or len(phone) > 50:
                messages.error(request, "تحقق من عنوان الفرع وهاتفه")
            else:
                branch.address, branch.phone = address, phone
                branch.save(update_fields=["address", "phone"])
                audit(user, "تعديل بيانات ترويسة الفرع", branch, "تحديث العنوان والهاتف للتصاريح الجديدة")
                messages.success(request, "تم حفظ بيانات ترويسة الفرع للتصاريح الجديدة")
            return redirect("branch_operations")
        if action in ("close", "open"):
            if not admin:
                raise PermissionDenied
            branch = get_object_or_404(
                Branch.objects.select_for_update(), pk=request.POST.get("branch")
            )
            reason = request.POST.get("reason", "").strip()
            if not reason or len(reason) > 5000:
                messages.error(
                    request, "أدخل سبب الإغلاق أو إعادة الفتح (حتى 5000 حرف)"
                )
            elif branch.is_closed == (action == "close"):
                messages.error(request, "لم تتغير حالة الفرع")
            else:
                branch.is_closed = action == "close"
                branch.closure_reason = reason if branch.is_closed else ""
                branch.closed_at = timezone.now() if branch.is_closed else None
                branch.closed_by = user if branch.is_closed else None
                branch.save(
                    update_fields=[
                        "is_closed",
                        "closure_reason",
                        "closed_at",
                        "closed_by",
                    ]
                )
                audit(
                    user,
                    "إغلاق فرع" if branch.is_closed else "إعادة فتح فرع",
                    branch,
                    reason,
                )
                messages.success(request, "حُفظت حالة الفرع")
            return redirect("branch_operations")
        elif action in ("receive", "reply"):
            item = get_object_or_404(
                BranchMessage.objects.select_for_update(),
                pk=request.POST.get("item"),
                recipient__in=senders,
            )
            body = request.POST.get("body", "").strip()
            if action == "reply" and not 0 < len(body) <= 5000:
                messages.error(request, "أدخل ردًا حتى 5000 حرف")
                return redirect("branch_operations")
            if not item.received:
                item.received, item.receiver = timezone.now(), user
                item.save(update_fields=["received", "receiver"])
                audit(user, "تأكيد استلام المراسلة", item, item.subject)
            if action == "reply":
                answer = BranchMessage.objects.create(
                    sender=item.recipient,
                    recipient=item.sender,
                    author=user,
                    reply_to=item,
                    body=body,
                    heading=letterhead(item.recipient),
                    subject=("رد على " + item.subject)[:150],
                )
                audit(user, "رد على مراسلة", answer, answer.subject)
            return redirect("branch_operations")
        elif action == "send":
            if not senders.exists():
                raise PermissionDenied
            if form.is_valid():
                item = form.save(commit=False)
                item.heading = letterhead(item.sender)
                item.author = user
                item.save()
                audit(
                    user,
                    "إرسال مراسلة بين الفروع" if item.recipient else "إضافة ملاحظة فرع",
                    item,
                    item.subject,
                )
                messages.success(
                    request, "حُفظت المراسلة" if item.recipient else "حُفظت الملاحظة"
                )
                return redirect("branch_operations")
        else:
            raise PermissionDenied
    mailbox = BranchMessage.objects.select_related("sender", "recipient", "author")
    if not admin:
        mailbox = mailbox.filter(Q(sender__in=branches) | Q(recipient__in=branches))
    if request.GET.get("letter"):
        item = get_object_or_404(mailbox, pk=request.GET["letter"])
        heading = with_profile(item.heading or letterhead(item.sender), "letter" if item.recipient_id else "note")
        if request.GET.get("format") == "pdf":
            from .pdf_output import memo_pdf, pdf_response
            from django.urls import reverse
            return pdf_response(request, memo_pdf(item, heading), f"memo-{item.pk}.pdf", reverse("branch_operations") + f"?letter={item.pk}")
        return render(request, "controls/memo.html", dict(item=item, h=heading))
    from django.core.paginator import Paginator

    page = Paginator(mailbox, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "controls/branches.html",
        dict(
            sender_ids=list(senders.values_list("pk", flat=True)),
            branches=branches,
            open_count=branches.filter(is_closed=False).count(),
            closed_count=branches.filter(is_closed=True).count(),
            branch_admin=admin,
            form=form,
            can_send=senders.exists(),
            mailbox=page,
        ),
    )
