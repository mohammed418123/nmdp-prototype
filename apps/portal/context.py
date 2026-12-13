from django.conf import settings

from . import menus


def can_manage_updates(user):
    return user.is_authenticated and user.is_active and user.is_superuser and user.username == "admin"


def portal_context(request):
    p = getattr(request.user, "profile", None) if request.user.is_authenticated else None
    ctx = {"me": p, "app_build": settings.APP_BUILD, "insets": _insets(), "can_manage_updates": can_manage_updates(request.user), "app_update": _app_update() if can_manage_updates(request.user) else None}
    import os
    ctx["can_device_lock"] = request.user.is_authenticated and os.environ.get("NMDP_DEVICE_LOCK") == "1"
    ctx.update(menus.build(request))
    from apps.controls.models import Office
    from apps.controls.service import grants, applicant_company
    ctx["office"] = Office.objects.filter(pk=1).first() or Office()
    from apps.controls.policy import denied
    ctx["can_transport"] = not denied(request.user,"transport","GET") and (request.user.is_superuser or grants(request.user).exists() or bool(applicant_company(request.user)) or _posted_center(request.user))
    ctx["back_url"] = _back(request, ctx)
    ctx["in_network"] = _in_network(request.user)
    ctx["my_unit"] = _unit(request.user)
    ctx["can_branch_operations"] = not denied(request.user, "branch_operations", "GET") and (request.user.is_superuser or grants(request.user).exists())
    return ctx


def _insets():
    """في تطبيق الهاتف (أندرويد 15 فأحدث) تمتد الصفحة تحت شريط الحالة وشريط التنقل؛
    التطبيق يقيس ارتفاعهما ويضعه هنا، فتترك الصفحة لهما مكانًا."""
    import os
    try:
        top, bottom = (int(x) for x in os.environ.get("NMDP_INSETS", "").split(","))
        return {"top": top, "bottom": bottom}
    except ValueError:
        return None


def _app_update():
    """في تطبيق الهاتف: تحديث نزل أو متاح، يضعه التطبيق هنا فيظهر تنبيه أعلى الصفحة."""
    import json
    import os
    try:
        return json.loads(os.environ.get("NMDP_UPDATE") or "null")
    except ValueError:
        return None


def _back(request, ctx):
    """وجهة زر الرجوع: الشاشة الأم في القائمة، أو الصفحة الرئيسية. لا زر في الصفحة الرئيسية نفسها."""
    path = request.path
    home = ctx.get("nav_home") or "/"
    crumb = ctx.get("crumb")
    if path in (home, "/", "/home/", "/login/"):
        return ""
    if crumb and crumb.get("url") and crumb["url"].split("#")[0] != path:
        return crumb["url"]
    if path.startswith("/controls/services/") and path != "/controls/services/":
        return "/controls/services/"
    return home


def _in_network(user):
    from apps.controls import network
    return network.is_member(user)


def _posted_center(user):
    from apps.controls.network import posted_center
    return posted_center(user)


def _unit(user):
    from apps.controls.network import posting
    p = posting(user)
    return p.unit if p else None
