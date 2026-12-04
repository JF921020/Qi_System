from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import Resolver404, resolve

from .permissions import is_top_admin

# The top administrator may only sign in/out, see the account page and manage permissions.
TOP_ADMIN_ALLOWED = {"login", "logout", "accounts:ad-login", "accounts:permissions", "main:account-settings"}


class TopAdminOnlyManagesPermissionsMiddleware:
    """Keep the top administrator out of every platform feature (calculation, IC data, history, prediction)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if is_top_admin(request.user):
            try:
                name = resolve(request.path_info).view_name
            except Resolver404:
                name = None
            if name is not None and name not in TOP_ADMIN_ALLOWED and not request.path_info.startswith("/favicon"):
                if request.method == "GET" and "/api/" not in request.path_info:
                    return redirect("accounts:permissions")
                return JsonResponse({"message": "最高管理員僅能管理使用者權限，無法使用平台功能。"}, status=403)
        return self.get_response(request)
