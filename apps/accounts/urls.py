from django.urls import path

from . import views

app_name = "accounts"

urlpatterns = [
    path("ad/login/", views.ad_login, name="ad-login"),
    path("permissions/", views.permissions_view, name="permissions"),
]
