from django.conf import settings

from . import menus


def portal_context(request):
    p = getattr(request.user, "profile", None) if request.user.is_authenticated else None
    ctx = {"me": p, "app_build": settings.APP_BUILD}
    ctx.update(menus.build(request))
    return ctx
