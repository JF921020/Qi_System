"""Who may do what on the platform.

- Guests may use the calculation page and browse IC data.
- Any signed-in AD account (an active platform user) may use every feature: IC import / edit / delete
  and managing their own history records.
- PlatformUser.can_manage_ic / can_manage_history are kept in the database but are not checked.
"""

from .models import platform_user_of


def is_platform_user(user):
    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return False
    account = platform_user_of(user)
    return bool(account and account.is_active)


def can_manage_ic(user):
    return is_platform_user(user)


def can_manage_history(user):
    return is_platform_user(user)


def role_label(user):
    return "平台使用者" if is_platform_user(user) else "尚未登入"


def context(request):
    """Template context: permission flags for the signed-in user."""
    user = getattr(request, "user", None)
    return {
        "can_manage_ic": can_manage_ic(user),
        "can_manage_history": can_manage_history(user),
        "role_label": role_label(user),
    }
