from django.urls import path

from . import views

app_name = "prediction"

urlpatterns = [
    path("prediction/api/coil-efficiency/", views.coil_efficiency, name="coil-efficiency"),
]
