"""Test helpers that drive the AD sign-in form without contacting an AD service."""

from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.urls import reverse

AD_SETTINGS = {"AD_AUTH_URL": "https://ad.example.test/webhook/test", "AD_AUTH_API_USER": "merry",
               "AD_AUTH_API_PASSWORD": "api-secret", "AD_AUTH_VERIFY": True, "AD_AUTH_TIMEOUT": 5,
               "AD_LOGIN_MAX_FAILURES": 5, "AD_LOGIN_LOCK_SECONDS": 900}


def ad_response(status=200, payload=None, json_error=False):
    """A fake requests.Response from the AD verification API."""
    response = MagicMock(status_code=status, ok=200 <= status < 400)
    if json_error:
        response.json.side_effect = ValueError("not json")
    else:
        response.json.return_value = {"success": True} if payload is None else payload
    return response


def ad_login(client, username="alice", password="correct-password", next_url=None, response=None, path=None):
    """Post the AD login form with requests.post mocked; returns (response, post_mock)."""
    with patch("requests.post", return_value=response or ad_response()) as post:
        result = client.post(path or reverse("login"),
                             {"username": username, "password": password, "next": next_url or ""})
    return result, post


def platform_user(username, *, is_active=True, password=None):
    """An AD platform account (as after sign-in); returns its internal Django user for force_login."""
    from apps.accounts.models import PlatformUser

    auth = get_user_model().objects.create_user(username=f"ad_{username}", password=password)
    PlatformUser.objects.create(ad_username=username, username=username, auth_user=auth, is_active=is_active)
    auth.refresh_from_db()
    return auth


# Every signed-in platform user can use all features; kept as a name for readability in feature tests.
manager_user = platform_user
