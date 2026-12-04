from django.contrib import admin

from .models import PlatformUser


@admin.register(PlatformUser)
class PlatformUserAdmin(admin.ModelAdmin):
    list_display = ("public_id", "username", "ad_username", "is_active", "can_manage_ic", "can_manage_history",
                    "last_login_at")
    list_filter = ("is_active", "can_manage_ic", "can_manage_history")
    search_fields = ("public_id", "username", "email", "ad_username")
    readonly_fields = ("public_id", "ad_username", "created_at", "last_login_at")
    fields = ("public_id", "username", "ad_username", "is_active", "can_manage_ic", "can_manage_history",
              "created_at", "last_login_at")

    def has_add_permission(self, request):
        return False  # Accounts are created only by verified AD sign-in.

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_module_permission(self, request):
        return request.user.is_superuser
