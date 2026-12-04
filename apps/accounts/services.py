import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from .ad import normalize_username
from .models import PlatformUser


def unique_username(name):
    base = re.sub(r"[^\w.+-]", "", name.split("@")[0])[:140] or "user"
    candidate, suffix = base, 1
    while PlatformUser.objects.filter(username__iexact=candidate).exists():
        suffix += 1
        candidate = f"{base}-{suffix}"
    return candidate


def ad_auth_user(key):
    """Password-less internal Django account for an AD user; reuses one left behind by a deleted platform user."""
    User = get_user_model()
    name = f"ad_{key}"[:150]
    user = User.objects.filter(username=name, platform_user__isnull=True).first()
    if user is None:
        user = User(username=name)
    user.email, user.is_superuser = "", False  # an orphan must not carry old rights into a new account
    user.set_unusable_password()
    user.save()
    return user


def top_admin_keys():
    return {normalize_username(name) for name in settings.PLATFORM_SUPERUSER_AD_USERS}


@transaction.atomic
def resolve_ad_user(login_name):
    """Create or map the platform user for an AD account the AD service has just verified.

    Returns (PlatformUser, created). Passing the AD service is enough to become an ordinary user
    (no feature permissions yet). Accounts listed in PLATFORM_SUPERUSER_AD_USERS become the top
    administrator; the flag follows the list on every sign-in. The caller must still check
    is_active, because the top administrator can disable an account.
    """
    key = normalize_username(login_name)
    if not key:
        raise ValueError("AD username is empty")
    now = timezone.now()
    top_admin = key in top_admin_keys()
    account = PlatformUser.objects.select_for_update().filter(ad_username=key).first()
    created = account is None
    if created:
        account = PlatformUser(ad_username=key, username=unique_username(key), auth_user=ad_auth_user(key),
                               is_active=True, last_login_at=now)
    if top_admin:
        account.is_active = True  # the top administrator cannot be locked out from the platform itself
    if account.auth_user.is_superuser != top_admin:
        account.auth_user.is_superuser = top_admin
        account.auth_user.save(update_fields=["is_superuser"])
    if account.is_active:
        account.last_login_at = now
    account.save()
    return account, created
