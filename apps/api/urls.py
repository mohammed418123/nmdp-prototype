from django.urls import path

from . import views as v

urlpatterns = [
    path("products", v.products),
    path("verify/<str:gtin>/<str:batch>", v.verify),
    path("certificates/<str:code>", v.certificate),
    path("applications", v.applications, name="api_applications"),
    path("movements", v.movements, name="api_movements"),
    path("recalls", v.recalls, name="api_recalls"),
    path("recalls/<int:pk>/acknowledge", v.recall_ack, name="api_recall_ack"),
    path("reports/adverse", v.adverse),
]
