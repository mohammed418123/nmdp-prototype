from django.urls import path

from . import views

app_name = "control"
urlpatterns = [
    path("", views.admin_home, name="admin_home"),
    path("setup/", views.setup, name="setup"),
    path("authority/", views.authority, name="authority"),
    path("authority/logo/<str:kind>/", views.logo_upload, name="logo_upload"),
    path("logo/<str:kind>/", views.logo, name="logo"),
    path("logo/<str:kind>/<int:pk>/", views.logo, name="logo_v"),
    path("branches/", views.branches, name="branches"),
    path("branches/<int:pk>/", views.branch, name="branch"),
    path("departments/", views.departments, name="departments"),
    path("general/", views.general, name="general"),
    path("backups/", views.backups, name="backups"),
    path("users/", views.users, name="users"),
    path("users/new/", views.user_new, name="user_new"),
    path("users/<int:pk>/", views.user, name="user"),
    path("users/<int:pk>/photo/", views.photo, name="photo"),
    path("users/<int:pk>/<str:op>/", views.user_action, name="user_action"),
    path("sessions/", views.sessions, name="sessions"),
    path("password/", views.password, name="password"),
    path("roles/", views.roles, name="roles"),
    path("roles/<int:pk>/", views.role, name="role"),
    path("delegations/", views.delegations, name="delegations"),
    path("refdata/", views.refdata, name="refdata"),
    path("refdata/governorates/", views.governorates, name="governorates"),
    path("refdata/<str:cat>/", views.refcat, name="refcat"),
    path("sequences/", views.sequences, name="sequences"),
]
