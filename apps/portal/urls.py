from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views as v

app_name = "portal"
urlpatterns = [
    path("", v.public, name="public"),
    path("report/", v.report, name="report"),
    path("verify/<str:code>/", v.verify_certificate, name="verify_cert"),
    path("certificate/<str:code>/", v.certificate, name="certificate"),
    path("login/", v.Login.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("home/", v.home, name="home"),
    path("facility/", v.facility, name="facility"),
    path("facility/apply/<str:service>/", v.facility_apply, name="facility_apply"),
    path("facility/app/<int:pk>/", v.facility_app, name="facility_app"),
    path("facility/recall/<int:pk>/ack/", v.facility_ack, name="facility_ack"),
    path("facility/movements/", v.facility_movement, name="facility_movement"),
    path("staff/", v.inbox, name="inbox"),
    path("staff/app/<int:pk>/", v.staff_app, name="staff_app"),
    path("staff/committee/", v.committee, name="committee"),
    path("staff/committee/add/<int:pk>/", v.committee_add, name="committee_add"),
    path("staff/pricing/", v.pricing, name="pricing"),
    path("staff/port/", v.port, name="port"),
    path("staff/port/permit/<int:permit>/arrival/", v.shipment_new, name="shipment_new"),
    path("staff/shipment/<int:pk>/", v.shipment, name="shipment"),
    path("staff/lab/", v.lab, name="lab"),
    path("staff/sample/<int:pk>/", v.sample, name="sample"),
    path("staff/registry/", v.registry, name="registry"),
    path("staff/product/<int:pk>/", v.product, name="product"),
    path("staff/batch/<int:pk>/", v.batch, name="batch"),
    path("staff/recalls/", v.recalls, name="recalls"),
    path("staff/recall/<int:pk>/", v.recall, name="recall"),
    path("staff/establishment/<int:pk>/", v.establishment, name="establishment"),
    path("staff/reports/", v.reports, name="reports"),
    path("staff/dashboard/", v.dashboard, name="dashboard"),
    path("staff/audit/", v.audit, name="audit"),
    path("inspector/", v.inspector, name="inspector"),
    path("inspector/visit/<int:pk>/", v.visit, name="visit"),
]
