from django.conf import settings

from . import menus


def portal_context(request):
    p = getattr(request.user, "profile", None) if request.user.is_authenticated else None
    ctx = {"me": p, "app_build": settings.APP_BUILD, "insets": _insets()}
    ctx.update(menus.build(request))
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
