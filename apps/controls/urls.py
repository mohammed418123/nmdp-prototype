from .previews import preview
from .studio import studio
from django.urls import path
from . import views as v
from .branches import branch_operations

urlpatterns = [
    path("preview/", preview, name="preview_forms"),
    path("studio/", studio, name="studio"),
    path("branches/", branch_operations, name="branch_operations"),
    path("", v.home, name="transport"),
    path("settings/", v.settings, name="identity"),
    path("settings/home-icon/", v.launcher_icon, name="launcher_icon"),
    path("new/", v.edit, name="new_permit"),
    path("<int:pk>/", v.detail, name="permit"),
    path("<int:pk>/edit/", v.edit, name="edit_permit"),
    path("<int:pk>/file/<str:fmt>/", v.download, name="permit_file"),
    path("verify/<uuid:token>/", v.verify, name="verify_permit"),
]
