from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

admin.site.site_header = "منصة الدواء الوطنية — الإدارة"

urlpatterns = [
    path("controls/", include("apps.controls.urls")),
    path("admin/", admin.site.urls),
    path("api/v1/", include("apps.api.urls")),
    path("", include("apps.portal.urls")),
]

import os

from django.contrib.staticfiles.views import serve as finder_serve

if os.environ.get("NMDP_STANDALONE"):  # نسختا ويندوز وأندرويد: الملفات الثابتة من داخل الحزمة مباشرة
    urlpatterns += [re_path(r"^static/(?P<path>.*)$", finder_serve, {"insecure": True})]
elif not settings.DEBUG:  # للعرض داخل الحاوية؛ في الإنتاج يخدم Nginx/APISIX الملفات الثابتة
    urlpatterns += [re_path(r"^static/(?P<path>.*)$", serve, {"document_root": settings.STATIC_ROOT})]
