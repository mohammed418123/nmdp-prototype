from . import menus


def portal_context(request):
    p = getattr(request.user, "profile", None) if request.user.is_authenticated else None
    ctx = {"me": p}
    ctx.update(menus.build(request))
    return ctx
