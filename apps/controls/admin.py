from django.contrib import admin
from .models import Branch, Grant, Mandate
from apps.core.models import Profile, audit
from apps.supply.models import InspectionVisit


class Tracked(admin.ModelAdmin):
    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        before = type(obj).objects.filter(pk=obj.pk).values().first()
        super().save_model(request, obj, form, change)
        audit(
            request.user,
            "تعديل إعدادات" if change else "إضافة إعدادات",
            obj,
            f"{before} ← {form.cleaned_data}",
        )


@admin.register(Grant)
class Grants(Tracked):
    list_display = [
        "user",
        "branch",
        "reference",
        "start",
        "end",
        "active",
        "create",
        "review",
        "approve",
        "revoke",
        "dispatch",
        "export",
    ]
    list_filter = ["branch", "active", "user"]


@admin.register(Mandate)
class Mandates(Tracked):
    list_display = [
        "officer",
        "site",
        "reference",
        "judicial",
        "start",
        "end",
        "active",
    ]
    list_filter = ["active", "officer"]


@admin.register(Branch)
class Branches(Tracked):
    list_display = ["name", "code", "area", "prefix", "phone", "is_closed"]
    readonly_fields = ["is_closed", "closure_reason", "closed_at", "closed_by"]


admin.site.register(Profile, Tracked)

from .models import Checklist


@admin.register(Checklist)
class ChecklistAdmin(Tracked):
    list_display = ["site_kind", "visit_kind", "version", "reference", "active"]

    def get_readonly_fields(self, request, obj=None):
        return (
            ("site_kind", "visit_kind", "version", "reference", "questions")
            if obj
            else ()
        )


from .models import Regulation


@admin.register(Regulation)
class Regulations(Tracked):
    list_display = ["reference", "title", "operation", "role", "status", "effective"]
    list_filter = ["status", "role"]
    search_fields = ["reference", "title", "note", "operation"]
