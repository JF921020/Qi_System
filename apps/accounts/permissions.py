"""Who may do what on the platform.

- Guests and ordinary users (any AD account that signed in) may use the calculation page and browse IC data.
- Feature permissions (PlatformUser.can_manage_ic / can_manage_history) unlock the write features.
- The top administrator (auth_user.is_superuser) only grants permissions and cannot use the features at all.
"""

from .models import PERMISSIONS, platform_user_of


def is_top_admin(user):
    return bool(getattr(user, "is_authenticated", False) and user.is_active and user.is_superuser)


def has_permission(user, field):
    if not getattr(user, "is_authenticated", False) or not user.is_active or user.is_superuser:
        return False
    account = platform_user_of(user)
    return bool(account and account.is_active and getattr(account, field))


def can_manage_ic(user):
    return has_permission(user, "can_manage_ic")


def can_manage_history(user):
    return has_permission(user, "can_manage_history")


def role_label(user):
    if not getattr(user, "is_authenticated", False):
        return "尚未登入"
    if is_top_admin(user):
        return "最高管理員"
    return "一般使用者"


def context(request):
    """Template context: permission flags for the signed-in user."""
    user = getattr(request, "user", None)
    return {
        "is_top_admin": is_top_admin(user),
        "can_manage_ic": can_manage_ic(user),
        "can_manage_history": can_manage_history(user),
        "role_label": role_label(user),
        "permission_choices": PERMISSIONS,
    }
