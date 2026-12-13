from django.urls import path

from . import views

app_name = "docs"
urlpatterns = [
    path("", views.templates, name="templates"),
    path("types/<int:pk>/", views.doc_type, name="doc_type"),
    path("types/<int:pk>/preview.<str:fmt>", views.preview, name="preview"),
    path("issued/", views.issued, name="issued"),
    path("issued/<int:pk>/", views.issued_doc, name="issued_doc"),
    path("issued/<int:pk>/file.<str:fmt>", views.issued_file, name="issued_file"),
]
