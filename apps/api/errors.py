"""كل رد خطأ يحمل رمزًا ثابتًا ورسالة بالعربية (الواجهات البرمجية، القسم 10)."""

from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_handler

from apps.core.rules import RuleViolation


def exception_handler(exc, context):
    if isinstance(exc, RuleViolation):
        return Response({"code": exc.code, "message": exc.message}, status=422)
    resp = drf_handler(exc, context)
    if resp is not None and isinstance(resp.data, dict) and "code" not in resp.data:
        resp.data = {"code": getattr(exc, "default_code", "error"), "message": str(resp.data.get("detail", resp.data))}
    return resp
