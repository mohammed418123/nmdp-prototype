from django import forms
from django.contrib.auth import get_user_model

from apps.core.models import Governorate, Profile

from . import catalog
from .models import AuthorityProfile, Branch, Delegation, Department, Employee, RefItem, Role, Sequence, UserRole

User = get_user_model()
DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class AuthorityForm(forms.ModelForm):
    note = forms.CharField(label="سبب التعديل", max_length=200)

    class Meta:
        model = AuthorityProfile
        exclude = ["version", "saved_by", "saved_at"]
        widgets = {"color": forms.TextInput(attrs={"type": "color"}), "color2": forms.TextInput(attrs={"type": "color"}),
                   "signatories": forms.Textarea(attrs={"rows": 3}), "doc_header": forms.Textarea(attrs={"rows": 3}),
                   "doc_footer": forms.Textarea(attrs={"rows": 2})}


class BranchForm(forms.ModelForm):
    class Meta:
        model = Branch
        fields = ["code", "name", "name_en", "kind", "parent", "governorate", "district", "address", "phones", "email",
                  "jurisdiction", "manager", "header_line", "signatory_name", "signatory_title", "footer", "own_sequence", "active"]
        widgets = {"jurisdiction": forms.CheckboxSelectMultiple}

    services = forms.MultipleChoiceField(label="الخدمات المسموح بتقديمها (لا شيء = كل الخدمات)", required=False,
                                         widget=forms.CheckboxSelectMultiple)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        from apps.workflow.models import Service
        self.fields["services"].choices = [("permits", "تصاريح نقل الأدوية")] + list(Service.choices)
        if self.instance.pk:
            self.fields["services"].initial = self.instance.services
        self.fields["manager"].queryset = User.objects.filter(profile__role__in=Profile.STAFF_ROLES | {"inspector"})
        self.fields["manager"].label_from_instance = lambda u: getattr(getattr(u, "profile", None), "full_name", u.username)

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.services = self.cleaned_data.get("services") or []
        if commit:
            obj.save()
            self.save_m2m()
        return obj


class DepartmentForm(forms.ModelForm):
    class Meta:
        model = Department
        fields = ["code", "name", "level", "branch", "parent", "active"]

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["parent"].queryset = Department.objects.filter(level="department")


def _staff_choices():
    return [(u.pk, f"{u.profile.full_name} — {u.profile.get_role_display()}")
            for u in User.objects.filter(profile__isnull=False).exclude(profile__role__in=Profile.FACILITY_ROLES)
            .select_related("profile").order_by("profile__full_name")]


class UserForm(forms.Form):
    username = forms.RegexField(label="اسم الدخول", regex=r"^[A-Za-z0-9_.@-]{3,40}$", max_length=40,
                                error_messages={"invalid": "حروف إنجليزية وأرقام فقط، من 3 إلى 40"})
    full_name = forms.CharField(label="الاسم الكامل", max_length=120)
    role = forms.ChoiceField(label="الدور الأساسي")
    branch = forms.ModelChoiceField(label="الفرع", queryset=Branch.objects.filter(active=True), required=False)
    department = forms.ModelChoiceField(label="الإدارة أو القسم", queryset=Department.objects.filter(active=True), required=False)
    governorate = forms.ModelChoiceField(label="نطاق المحافظة", queryset=Governorate.objects.all(), required=False)
    manager = forms.TypedChoiceField(label="المسؤول المباشر", required=False, coerce=int, empty_value=None)
    job_title = forms.ModelChoiceField(label="المسمى الوظيفي", queryset=RefItem.objects.filter(category="job_title", active=True), required=False)
    employee_no = forms.CharField(label="الرقم الوظيفي", required=False, max_length=30)
    phone = forms.CharField(label="الهاتف", required=False, max_length=30)
    email = forms.EmailField(label="البريد", required=False)
    photo = forms.FileField(label="صورة الموظف (PNG أو JPEG حتى 1 ميغابايت)", required=False)
    appointment_no = forms.CharField(label="رقم قرار التعيين", required=False, max_length=40)
    appointment_date = forms.DateField(label="تاريخ قرار التعيين", required=False, widget=DATE)
    assignment_no = forms.CharField(label="رقم قرار التكليف", required=False, max_length=40)
    assignment_date = forms.DateField(label="تاريخ قرار التكليف", required=False, widget=DATE)
    judicial_no = forms.CharField(label="رقم قرار منح صفة الضبطية القضائية", required=False, max_length=40)
    judicial_until = forms.DateField(label="الصفة سارية حتى", required=False, widget=DATE)
    account_expires = forms.DateField(label="ينتهي الحساب في (فارغ = لا ينتهي)", required=False, widget=DATE)

    def __init__(self, *a, user=None, **kw):
        super().__init__(*a, **kw)
        self.user = user
        self.fields["role"].choices = [(c, n) for c, n in Profile.Role.choices if c not in Profile.FACILITY_ROLES]
        self.fields["manager"].choices = [("", "—")] + [c for c in _staff_choices() if not user or c[0] != user.pk]
        if user:
            self.fields["username"].disabled = True

    def clean_username(self):
        v = self.cleaned_data["username"]
        if not self.user and User.objects.filter(username__iexact=v).exists():
            raise forms.ValidationError("اسم الدخول مستخدم من قبل.")
        return self.user.username if self.user else v

    def clean_photo(self):
        f = self.cleaned_data.get("photo")
        if f:
            if f.size > 1024 * 1024:
                raise forms.ValidationError("الصورة أكبر من 1 ميغابايت.")
            head = f.read(4); f.seek(0)
            if not (head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8")):
                raise forms.ValidationError("الصورة ليست PNG أو JPEG.")
        return f

    def clean(self):
        d = super().clean()
        if d.get("role") == "inspector" and not (d.get("judicial_no") or d.get("assignment_no")):
            self.add_error("judicial_no", "المفتش يحتاج قرار صفة الضبطية القضائية أو قرار تكليف (اللائحة الضبطية 3/2014).")
        return d


class GrantForm(forms.ModelForm):
    class Meta:
        model = UserRole
        fields = ["role", "scope", "branches", "basis_type", "basis_no", "basis_date", "starts", "ends"]
        widgets = {"basis_date": DATE, "starts": DATE, "ends": DATE, "branches": forms.CheckboxSelectMultiple}

    reason = forms.CharField(label="سبب الإسناد", max_length=200)

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["role"].queryset = Role.objects.filter(active=True)

    def clean(self):
        d = super().clean()
        role = d.get("role")
        if role:
            probe = UserRole(role=role, basis_type=d.get("basis_type") or "none", basis_no=d.get("basis_no") or "",
                             basis_date=d.get("basis_date"))
            problems = probe.legal_problems()
            if problems:
                raise forms.ValidationError(["لا يمكن تفعيل هذا الإسناد:"] + sorted(set(problems)))
        if d.get("scope") == "branches" and not d.get("branches"):
            self.add_error("branches", "اختر الفروع.")
        return d


class RoleForm(forms.ModelForm):
    class Meta:
        model = Role
        fields = ["code", "name", "description", "is_group", "default_scope", "active"]


class DelegationForm(forms.ModelForm):
    class Meta:
        model = Delegation
        fields = ["kind", "from_user", "to_user", "modules", "decision_no", "decision_date", "starts", "ends", "reason"]
        widgets = {"decision_date": DATE, "starts": DATE, "ends": DATE}

    modules = forms.MultipleChoiceField(label="الوحدات المفوضة (لا شيء = كل ما يملكه المفوِّض)", required=False,
                                        widget=forms.CheckboxSelectMultiple,
                                        choices=[(m[0], m[1]) for m in catalog.MODULES])

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        qs = User.objects.filter(profile__isnull=False).exclude(profile__role__in=Profile.FACILITY_ROLES)
        for f in ("from_user", "to_user"):
            self.fields[f].queryset = qs
            self.fields[f].label_from_instance = lambda u: f"{u.profile.full_name} — {u.profile.get_role_display()}"


class RefForm(forms.ModelForm):
    class Meta:
        model = RefItem
        fields = ["code", "name", "name_en", "parent", "governorate", "order", "active"]


class SequenceForm(forms.ModelForm):
    class Meta:
        model = Sequence
        fields = ["name", "prefix", "dept_code", "pattern", "digits", "start", "reset", "per_branch"]

    def clean_pattern(self):
        p = self.cleaned_data["pattern"]
        if "{seq}" not in p:
            raise forms.ValidationError("الصيغة يجب أن تحتوي {seq}.")
        try:
            p.format(prefix="X", branch="B", dept="D", year="2026", month="01", seq="1")
        except (KeyError, IndexError, ValueError):
            raise forms.ValidationError("في الصيغة رمز غير معروف. المتاح: {prefix} {branch} {dept} {year} {month} {seq}")
        return p
