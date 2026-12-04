"""Test helpers that drive the Google sign-in flow without contacting Google."""

from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.urls import reverse

GOOGLE_SETTINGS = {"GOOGLE_OAUTH_CLIENT_ID": "test-client.apps.googleusercontent.com",
                   "GOOGLE_OAUTH_CLIENT_SECRET": "test-secret", "GOOGLE_ALLOWED_DOMAINS": []}


def claims(email="alice@example.com", sub="1001", **extra):
    return {"sub": sub, "email": email, "email_verified": True, **extra}


def google_login(client, verified_claims, next_url=None, start_path=None, callback_path=None):
    """Run start -> callback with fetch_claims mocked; returns (start_response, callback_response, mock)."""
    start = client.get(start_path or reverse("accounts:google-start"), {"next": next_url} if next_url else {})
    query = parse_qs(urlsplit(start["Location"]).query)
    with patch("apps.accounts.google.fetch_claims", return_value=verified_claims) as fetch:
        callback = client.get(callback_path or reverse("accounts:google-callback"),
                              {"state": query["state"][0], "code": "auth-code"})
    return start, callback, fetch


def platform_user(username, *, is_active=True, password=None):
    """A Google platform account (as after sign-in); returns its internal Django user for force_login."""
    from apps.accounts.models import PlatformUser

    auth = get_user_model().objects.create_user(username=f"google_{username}", password=password)
    PlatformUser.objects.create(google_sub=f"sub-{username}", email=f"{username}@example.com", username=username,
                                auth_user=auth, is_active=is_active)
    auth.refresh_from_db()
    return auth


# Every signed-in platform user can use all features; kept as a name for readability in feature tests.
manager_user = platform_user
