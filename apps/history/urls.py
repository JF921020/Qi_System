from django.urls import path

from . import views

app_name = "history"

urlpatterns = [
    path("history/manage/", views.record_list, name="list"),
    path("history/manage/new/", views.record_create, name="create"),
    path("history/manage/<int:pk>/edit/", views.record_edit, name="edit"),
    path("history/manage/<int:pk>/delete/", views.record_delete, name="delete"),
    path("history/manage/<int:pk>/images/<int:image_pk>/delete/", views.image_delete, name="image-delete"),
    path("history/images/<int:pk>", views.image, name="image"),
]
