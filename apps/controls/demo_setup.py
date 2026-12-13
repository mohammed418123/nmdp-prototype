"""One-time fixtures for standalone demo installations only."""
from datetime import timedelta
from django.db import transaction
from django.utils.timezone import localdate
from django.contrib.auth.models import User
from apps.core.models import Governorate
from apps.supply.models import InspectionVisit
from apps.supply.services import INSPECTION_CHECKLIST
from .models import Branch, Grant, Checklist, Office

AREAS = {
    "SA": "أمانة العاصمة", "SN": "صنعاء", "AD": "عدن", "AB": "أبين",
    "IB": "إب", "BA": "البيضاء", "JA": "الجوف", "HU": "الحديدة",
    "DA": "الضالع", "MA": "المحويت", "MR": "المهرة", "TA": "تعز",
    "HJ": "حجة", "HD": "حضرموت", "DH": "ذمار", "RA": "ريمة",
    "SH": "شبوة", "SD": "صعدة", "AM": "عمران", "LA": "لحج",
    "MB": "مأرب", "SU": "أرخبيل سقطرى",
}
ALIASES = {"SU": ["سقطرى"], "SA": ["امانة العاصمة", "أمانة العاصمة صنعاء"],
           "MB": ["مارب"], "IB": ["اب"], "AB": ["ابين"]}


@transaction.atomic
def configure_demo():
    today = localdate()
    users = {u.username: u for u in User.objects.filter(
        username__in=["reception","head","dg"],is_active=True
    ).select_related("profile") if getattr(u,"profile",None) and
        u.profile.role == u.username and not u.profile.establishment_id}
    office, _ = Office.objects.get_or_create(pk=1)
    if not office.verify_base:
        office.verify_base = "http://127.0.0.1:8765"
        office.save(update_fields=["verify_base"])
    for code, name in AREAS.items():
        area = Governorate.objects.filter(name__in=[name,*ALIASES.get(code,[])]).first()
        if not area:
            area = Governorate.objects.create(name=name)
        branch = Branch.objects.filter(area=area).exclude(level__in=["center", "office"]).first()
        if branch:
            legacy = {("SAMPLE","فرع تجريبي","SA"),("ADENTEST","فرع عدن التجريبي","AD")}
            if (branch.code,branch.name,code) not in legacy:
                continue
            if not Branch.objects.filter(name="فرع "+name).exists():
                branch.name = "فرع "+name
                if branch.address in ("عنوان افتراضي","عدن • بيانات تجريبية"):
                    branch.address = name+" • الجمهورية اليمنية"
                branch.save(update_fields=["name","address"])
        else:
            label = "فرع "+name
            if Branch.objects.filter(name=label).exists():
                label += " • "+code
            key = "YE"+code
            index = 0
            while Branch.objects.filter(code=key).exists():
                index += 1
                key = f"YE{code}{index}"
            branch = Branch.objects.create(area=area,name=label,code=key,address=name+" • الجمهورية اليمنية")
        if branch.is_closed or Grant.objects.filter(branch=branch).exists():
            continue
        for user, right in (("reception","create"),("head","review"),("dg","approve")):
            if user in users:
                Grant.objects.create(user=users[user],branch=branch,start=today,end=today+timedelta(days=30),
                    reference="تفويض تجريبي لمدة ٣٠ يومًا",dispatch=user=="reception",
                    export=user=="dg",revoke=user=="dg",**{right:True})
    for kind in ("agent","importer","manufacturer"):
        for visit in InspectionVisit.Kind.values:
            if not Checklist.objects.filter(site_kind=kind,visit_kind=visit).exists():
                Checklist.objects.create(site_kind=kind,visit_kind=visit,version="DEMO-1",
                    reference="قائمة تجريبية للمعاينة",active=True,
                    questions="\n".join(INSPECTION_CHECKLIST[kind]))


TRAINING_REF = "تفويض مسؤول النظام الكامل للتجربة المحلية"
OLD_TRAINING_REF = "تفويض إنشاء المسودات للتجربة المحلية"


def local_training(user):
    import os
    return (os.environ.get("NMDP_STANDALONE") == "1" and user.is_authenticated
            and user.is_active and user.username in ("admin", "reception", "head", "dg")
            and getattr(getattr(user, "profile", None), "role", "") == user.username
            and not getattr(user.profile, "establishment_id", None))


def training_admin(user):
    return local_training(user) and user.is_superuser and user.username == "admin"


@transaction.atomic
def configure_permit_training():
    """Full workflow access for the main administrator on the seeded local demo only."""
    admin = User.objects.filter(username="admin", is_superuser=True, is_active=True).first()
    if not admin or not training_admin(admin):
        return
    today = localdate()
    demo = Grant.objects.filter(reference__in=["محاكاة للتجربة", "تفويض تجريبي لمدة ٣٠ يومًا"])
    if not demo.exists():
        return
    flags = dict(create=True, review=True, approve=True, revoke=True, dispatch=True, export=True)
    for branch in Branch.objects.all():
        grant = Grant.objects.filter(user=admin, branch=branch, reference__in=[TRAINING_REF, OLD_TRAINING_REF]).first()
        if not grant:
            Grant.objects.create(user=admin, branch=branch, start=today, end=today+timedelta(days=30),
                                 reference=TRAINING_REF, **flags)
        elif grant.reference != TRAINING_REF or not grant.active or grant.start > today or grant.end < today or not all(getattr(grant, k) for k in flags):
            grant.reference = TRAINING_REF
            grant.start, grant.end, grant.active = today, today+timedelta(days=30), True
            for k, v in flags.items():
                setattr(grant, k, v)
            grant.save()
