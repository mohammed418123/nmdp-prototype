from django.urls import path

from . import views

app_name = "inspection"
urlpatterns = [
    path("checklists/", views.checklists, name="checklists"),
    path("checklists/<int:pk>/", views.checklist, name="checklist"),
    path("visits/", views.visits, name="visits"),
]
