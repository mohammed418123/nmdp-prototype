from django import forms

from apps.control.models import Branch, GeneralSettings, RefItem
from apps.core.models import Establishment

from .models import Driver, TransportPermit, Vehicle


def ref(category):
    return RefItem.objects.filter(category=category, active=True).order_by("order", "name")


class PermitForm(forms.ModelForm):
    new_plate = forms.CharField(label="أو سيارة جديدة: رقمها", required=False, max_length=30)
    new_vehicle_kind = forms.ModelChoiceField(label="نوعها", queryset=RefItem.objects.none(), required=False)
    new_vehicle_color = forms.CharField(label="لونها", required=False, max_length=30)
    new_driver_name = forms.CharField(label="أو سائق جديد: اسمه", required=False, max_length=120)
    new_driver_id = forms.CharField(label="رقم هويته", required=False, max_length=30)
    new_driver_phone = forms.CharField(label="هاتفه", required=False, max_length=30)

    class Meta:
        model = TransportPermit
        fields = ["kind", "transport_mode", "use", "branch", "subject", "sender", "receiver", "receiver_name", "receiver_address",
                  "from_place", "to_place", "goods_type", "cartons", "invoice_no", "invoice_date", "vehicle", "driver",
                  "travel_date", "valid_days", "notes"]
        widgets = {"invoice_date": forms.DateInput(attrs={"type": "date"}), "travel_date": forms.DateInput(attrs={"type": "date"}),
                   "notes": forms.Textarea(attrs={"rows": 2})}
        help_texts = {"receiver": "اختر من المنشآت المسجلة، أو اكتب اسم الجهة وعنوانها إن لم تكن مسجلة.",
                      "valid_days": "المدة الافتراضية من الإعدادات العامة."}

    def __init__(self, *a, facility=None, **kw):
        super().__init__(*a, **kw)
        self.facility = facility
        self.fields["kind"].queryset = ref("permit_kind")
        self.fields["transport_mode"].queryset = ref("transport_mode")
        self.fields["new_vehicle_kind"].queryset = ref("vehicle_kind")
        self.fields["branch"].queryset = Branch.objects.filter(active=True)
        ests = Establishment.objects.order_by("name")
        self.fields["receiver"].queryset = ests
        self.fields["receiver"].required = False
        if facility:
            self.fields["sender"].queryset = Establishment.objects.filter(pk=facility.pk)
            self.fields["sender"].initial = facility.pk
            self.fields["sender"].disabled = True
            self.fields["vehicle"].queryset = Vehicle.objects.filter(active=True, owner=facility)
            self.fields["driver"].queryset = Driver.objects.filter(active=True, establishment=facility)
        else:
            self.fields["sender"].queryset = ests
            self.fields["vehicle"].queryset = Vehicle.objects.filter(active=True)
            self.fields["driver"].queryset = Driver.objects.filter(active=True)
        if not self.instance.pk:
            self.fields["valid_days"].initial = GeneralSettings.get()["permit_valid_days"]
        self.fields["branch"].required = False

    def clean(self):
        c = super().clean()
        if not c.get("receiver") and not c.get("receiver_name"):
            self.add_error("receiver_name", "اختر الجهة المستلمة أو اكتب اسمها.")
        if c.get("new_plate"):
            if Vehicle.objects.filter(plate=c["new_plate"].strip()).exists():
                c["vehicle"] = Vehicle.objects.get(plate=c["new_plate"].strip())
            c["_new_vehicle"] = True
        if c.get("new_driver_name") and not c.get("new_driver_id"):
            self.add_error("new_driver_id", "رقم الهوية مطلوب للسائق الجديد.")
        vd = c.get("valid_days") or 0
        if vd < 1 or vd > 60:
            self.add_error("valid_days", "المدة من يوم إلى 60 يومًا.")
        return c

    def save(self, commit=True):
        p = super().save(commit=False)
        c = self.cleaned_data
        owner = self.facility or c.get("sender")
        if c.get("new_plate") and not (p.vehicle and p.vehicle.plate == c["new_plate"].strip()):
            p.vehicle = Vehicle.objects.create(plate=c["new_plate"].strip(), kind=c.get("new_vehicle_kind"),
                                               color=c.get("new_vehicle_color", ""), owner=owner)
        if c.get("new_driver_name"):
            d = Driver.objects.filter(id_no=c["new_driver_id"].strip()).first()
            p.driver = d or Driver.objects.create(name=c["new_driver_name"].strip(), id_no=c["new_driver_id"].strip(),
                                                  phone=c.get("new_driver_phone", ""), establishment=owner)
        if self.facility:
            p.sender = self.facility
        if commit:
            p.save()
        return p


class ImportForm(forms.Form):
    file = forms.FileField(label="ملف Excel أو CSV", help_text="الصف الأول عناوين الأعمدة، مثل: الاسم التجاري، التشغيلة، الانتهاء، الكمية.")
    replace = forms.BooleanField(label="استبدال الأصناف الحالية", required=False)


class AttachForm(forms.Form):
    kind = forms.ModelChoiceField(label="نوع المرفق", queryset=RefItem.objects.none(), required=False)
    file = forms.FileField(label="الملف")

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["kind"].queryset = ref("attachment_kind")
