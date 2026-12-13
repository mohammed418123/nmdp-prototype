from .previews import preview
from .studio import studio
from django.urls import path
from . import views as v
from .branches import branch_operations
from . import network_views as n

urlpatterns = [
    path("preview/", preview, name="preview_forms"),
    path("studio/", studio, name="studio"),
    path("branches/", branch_operations, name="branch_operations"),
    path("network/", n.structure, name="network"),
    path("network/board/", n.board, name="network_board"),
    path("network/permissions/", n.permissions, name="permissions"),
    path("network/unit/<int:pk>/", n.unit, name="unit"),
    path("tasks/", n.my_tasks, name="my_tasks"),
    path("escalations/", n.escalations, name="escalations"),
    path("escalations/<int:pk>/", n.escalation, name="escalation"),
    path("circulars/", n.circulars, name="circulars"),
    path("circulars/<int:pk>/", n.circular, name="circular"),
    path("services/", n.services, name="services"),
    path("services/<str:code>/", n.service, name="service"),
    path("", v.home, name="transport"),
    path("settings/", v.settings, name="identity"),
    path("settings/home-icon/", v.launcher_icon, name="launcher_icon"),
    path("new/", v.edit, name="new_permit"),
    path("<int:pk>/", v.detail, name="permit"),
    path("<int:pk>/edit/", v.edit, name="edit_permit"),
    path("<int:pk>/file/<str:fmt>/", v.download, name="permit_file"),
    path("verify/<uuid:token>/", v.verify, name="verify_permit"),
]
