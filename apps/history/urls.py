from django.urls import path

from . import views

app_name = "history"

# Records are created and edited from the main page's history dialog; these endpoints answer JSON.
urlpatterns = [
    path("history/api/records/", views.record_save, name="record-create"),
    path("history/api/records/<int:pk>/", views.record_save, name="record-update"),
    path("history/api/records/<int:pk>/delete/", views.record_delete, name="record-delete"),
    path("history/api/records/<int:pk>/images/<int:image_pk>/delete/", views.image_delete, name="image-delete"),
    path("history/images/<int:pk>", views.image, name="image"),
    path("history/export/", views.export, name="export"),
]
