from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver
from django.utils import timezone


@receiver(user_logged_in)
def _login(sender, request, user, **kw):
    from apps.core.models import audit

    from .models import UserSession
    if request is None:
        return
    if not request.session.session_key:
        request.session.save()
    UserSession.objects.create(user=user, session_key=request.session.session_key,
                               ip=request.META.get("REMOTE_ADDR", "")[:60],
                               device=request.META.get("HTTP_USER_AGENT", "")[:250])
    audit(user, "login", user, "تسجيل دخول")


@receiver(user_logged_out)
def _logout(sender, request, user, **kw):
    from .models import UserSession
    if request is not None and request.session.session_key:
        UserSession.objects.filter(session_key=request.session.session_key, ended_at=None).update(ended_at=timezone.now())
