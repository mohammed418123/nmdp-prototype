from django.urls import path

from . import views as v

app_name = "permits"
urlpatterns = [
    path("", v.permits, name="permits"),
    path("new/", v.permit_new, name="permit_new"),
    path("verify/", v.permit_verify_staff, name="permit_verify_staff"),
    path("lookup/", v.permit_lookup, name="permit_lookup"),
    path("vehicles/", v.vehicles, name="vehicles"),
    path("<int:pk>/", v.permit, name="permit"),
    path("<int:pk>/items/", v.permit_items, name="permit_items"),
    path("<int:pk>/file.<str:fmt>", v.permit_doc, name="permit_doc"),
    path("<int:pk>/attachments/<int:att>/", v.permit_attachment, name="permit_attachment"),
    path("api/", v.api_list, name="api_list"),
    path("api/<int:pk>/<str:op>/", v.api_action, name="api_action"),
]
