from django.urls import path

from . import views as v

urlpatterns = [
    path("products", v.products),
    path("verify/<str:gtin>/<str:batch>", v.verify),
    path("certificates/<str:code>", v.certificate),
    path("applications", v.applications),
    path("movements", v.movements),
    path("recalls", v.recalls),
    path("recalls/<int:pk>/acknowledge", v.recall_ack),
    path("reports/adverse", v.adverse),
]
