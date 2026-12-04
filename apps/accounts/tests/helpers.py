"""Test helpers for AD sign-in and the permission model."""

from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse

AD_SETTINGS = {"AD_AUTH_URL": "https://ad.example.test/api/auth", "AD_AUTH_API_USER": "merry",
               "AD_AUTH_API_PASSWORD": "api-secret", "AD_AUTH_TIMEOUT": 10, "AD_AUTH_VERIFY": True,
               "PLATFORM_SUPERUSER_AD_USERS": [], "AD_LOGIN_MAX_FAILURES": 5}


def ad_login(client, username="a123", next_url=None, path=None):
    """Sign in through the AD form with the AD service mocked to accept the password."""
    cache.clear()  # failed sign-ins in other tests share the client IP and could trip the lockout
    response = Mock(status_code=200, ok=True)
    response.json.return_value = {"success": True}
    data = {"username": username, "password": "pw", **({"next": next_url} if next_url is not None else {})}
    with patch("requests.post", return_value=response):
        return client.post(path or reverse("accounts:ad-login"), data)


def platform_user(username, *, top_admin=False, is_active=True, password=None, **permissions):
    """An AD platform account (as after sign-in); returns its internal Django user for force_login."""
    from apps.accounts.models import PlatformUser

    auth = get_user_model().objects.create_user(username=f"ad_{username}", password=password,
                                                is_superuser=top_admin)
    PlatformUser.objects.create(ad_username=username, username=username, auth_user=auth, is_active=is_active,
                                **permissions)
    auth.refresh_from_db()
    return auth


def manager_user(username, password=None):
    """An ordinary user granted every feature permission (what used to be a "manager")."""
    return platform_user(username, password=password, can_manage_ic=True, can_manage_history=True)
