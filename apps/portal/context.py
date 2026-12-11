def portal_context(request):
    p = getattr(request.user, "profile", None) if request.user.is_authenticated else None
    return {"me": p}
