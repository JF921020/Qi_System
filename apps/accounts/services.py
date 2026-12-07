import re

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .ad import ADAuthError
from .models import PlatformUser


def unique_username(base):
    base = re.sub(r"[^\w.+-]", "", base)[:140] or "user"
    name, suffix = base, 1
    while PlatformUser.objects.filter(username__iexact=name).exists():
        suffix += 1
        name = f"{base}-{suffix}"
    return name


def internal_auth_user(ad_username):
    """A password-less Django account that only carries the session."""
    User = get_user_model()
    base = f"ad_{ad_username}"[:140]
    name, suffix = base, 1
    while User.objects.filter(username=name).exists():
        suffix += 1
        name = f"{base}-{suffix}"
    user = User(username=name)
    user.is_superuser = False  # every platform user is an ordinary user; no account carries extra rights
    user.set_unusable_password()
    user.save()
    return user


@transaction.atomic
def resolve_ad_user(ad_username):
    """Create or load the platform user for an AD account the AD service just accepted.

    Returns (PlatformUser, created). Any accepted AD account becomes an ordinary user who can use every
    platform feature. A disabled account (is_active = False) cannot sign in.
    """
    ad_username = ad_username.strip().lower()
    account = PlatformUser.objects.select_for_update().filter(ad_username=ad_username).first()
    created = account is None
    if created:
        account = PlatformUser(ad_username=ad_username, username=unique_username(ad_username),
                               auth_user=internal_auth_user(ad_username))
    elif not account.is_active:
        raise ADAuthError("此帳號已停用，請聯絡系統管理者。")
    account.last_login_at = timezone.now()
    account.save()
    return account, created
