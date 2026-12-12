from django import forms

from apps.control.models import RefItem
from apps.core.models import Establishment

from .models import ChecklistItem, ChecklistTemplate


class TemplateForm(forms.ModelForm):
    est_kinds = forms.MultipleChoiceField(label="أنواع المنشآت (بلا اختيار = الكل)", required=False,
                                          choices=Establishment.Kind.choices, widget=forms.CheckboxSelectMultiple)
    visit_kinds = forms.MultipleChoiceField(label="أنواع الزيارات (بلا اختيار = الكل)", required=False,
                                            widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = ChecklistTemplate
        fields = ["name", "est_kinds", "visit_kinds", "active", "notes"]
        widgets = {"notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["visit_kinds"].choices = [(r.code, r.name) for r in RefItem.of("visit_kind")]


class ItemForm(forms.ModelForm):
    class Meta:
        model = ChecklistItem
        fields = ["section", "text", "legal_ref", "critical", "rule", "order", "active"]
