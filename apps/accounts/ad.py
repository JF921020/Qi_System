"""Client for the company AD account verification API (POST JSON with Basic auth; see docs/ad-login.md)."""

import base64
import logging

from django.conf import settings

logger = logging.getLogger(__name__)

MAX_USERNAME_LENGTH = 150
MAX_PASSWORD_LENGTH = 256


class ADAuthError(Exception):
    """Sign-in failed; the message is safe to show to the user.

    rejected=True means the AD service answered success=false (wrong account or password);
    False means the service could not be reached or answered unexpectedly.
    """

    def __init__(self, message, rejected=False):
        super().__init__(message)
        self.rejected = rejected


def is_configured():
    return bool(settings.AD_AUTH_URL and settings.AD_AUTH_API_USER and settings.AD_AUTH_API_PASSWORD)


def normalize_username(value):
    """Account key: lower case without a DOMAIN\\ prefix or @domain suffix, so both spellings map to one user."""
    name = str(value or "").strip()
    name = name.rsplit("\\", 1)[-1]
    name = name.split("@", 1)[0]
    return name.strip().lower()


def encode(value):
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def verify_credentials(username, password):
    """Return normally when the AD service answers success=true; otherwise raise ADAuthError."""
    try:
        import requests
    except ImportError as error:
        logger.exception("AD login dependency is missing")
        raise ADAuthError("伺服器缺少 requests 套件，請聯絡系統管理者。") from error

    try:
        response = requests.post(
            settings.AD_AUTH_URL,
            json={"username": encode(username), "password": encode(password)},
            auth=(settings.AD_AUTH_API_USER, settings.AD_AUTH_API_PASSWORD),
            timeout=settings.AD_AUTH_TIMEOUT,
            verify=settings.AD_AUTH_VERIFY,
            allow_redirects=False,
        )
    except requests.RequestException as error:
        logger.warning("AD authentication service unreachable: %s", error.__class__.__name__)
        raise ADAuthError("無法連線至 AD 認證服務，請稍後再試。") from error

    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict) and payload.get("success") is True and response.ok:
        return
    if isinstance(payload, dict) and payload.get("success") is False:
        message = str(payload.get("message") or "").strip()[:200]
        logger.info("AD sign-in rejected for %r: HTTP %s %s", username, response.status_code, message)
        raise ADAuthError(message or "帳號或密碼錯誤。", rejected=True)
    logger.warning("AD authentication service answered unexpectedly: HTTP %s", response.status_code)
    raise ADAuthError("AD 認證服務回應異常，請稍後再試或聯絡系統管理者。")
