"""Client for the AD account verification API.

The API is the company AD verification webhook. In test environments it is the drop-in test service in
tools/ad_auth/, which answers the same contract, so switching only changes AD_AUTH_URL and the API account.

Contract
    POST AD_AUTH_URL
    Authorization: Basic base64(AD_AUTH_API_USER:AD_AUTH_API_PASSWORD)
    JSON body {"username": base64(account), "password": base64(password)}
    2xx {"success": true}          credentials accepted
    {"success": false, ...}        credentials rejected (wrong password, disabled or unknown account)
    401/403 without "success"      the API account itself was rejected (server misconfiguration)
    anything else                  the service is unavailable or misbehaving
"""

import base64
import logging
import re

from django.conf import settings

logger = logging.getLogger(__name__)

# sAMAccountName characters; "MERRY\\joseph" and "joseph@merry.com.tw" are reduced to "joseph".
USERNAME_RE = re.compile(r"^[a-z0-9._-]{1,64}$")
MAX_PASSWORD_LENGTH = 256


class ADAuthError(Exception):
    """Sign-in failed; the message is safe to show to the user.

    rejected=True: the AD service answered that the account or password is wrong.
    rejected=False: the service could not be reached or is misconfigured.
    """

    def __init__(self, message, rejected=False):
        super().__init__(message)
        self.rejected = rejected


def is_configured():
    return bool(settings.AD_AUTH_URL and settings.AD_AUTH_API_USER and settings.AD_AUTH_API_PASSWORD)


def normalize_username(value):
    """Return the bare account name in lower case, or "" when it is not a valid AD account name."""
    name = str(value or "").strip()
    name = name.rsplit("\\", 1)[-1]
    name = name.split("@", 1)[0]
    name = name.strip().lower()
    return name if USERNAME_RE.fullmatch(name) else ""


def _b64(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def verify_credentials(username, password):
    """Return normally when the AD service accepts the credentials; otherwise raise ADAuthError."""
    if not is_configured():
        raise ADAuthError("尚未設定 AD 驗證服務，請聯絡系統管理者。")
    try:  # imported lazily so the rest of the site works without it
        import requests
    except ImportError as error:
        logger.exception("requests is missing")
        raise ADAuthError("伺服器缺少 requests 套件，請聯絡系統管理者。") from error

    try:
        response = requests.post(
            settings.AD_AUTH_URL,
            json={"username": _b64(username), "password": _b64(password)},
            auth=(settings.AD_AUTH_API_USER, settings.AD_AUTH_API_PASSWORD),
            headers={"Accept": "application/json"},
            timeout=settings.AD_AUTH_TIMEOUT,
            verify=settings.AD_AUTH_VERIFY,
            allow_redirects=False,
        )
    except requests.RequestException as error:
        logger.warning("AD verification API unreachable: %s", type(error).__name__)
        raise ADAuthError("無法連線至 AD 驗證服務，請稍後再試。") from error

    try:
        payload = response.json()
    except ValueError:
        payload = None
    if not isinstance(payload, dict):
        logger.warning("AD verification API returned a non-JSON answer: HTTP %s", response.status_code)
        raise ADAuthError("AD 驗證服務回應異常，請稍後再試。")
    if response.ok and payload.get("success") is True:
        return
    if payload.get("success") is False and response.status_code < 500:
        logger.info("AD sign-in rejected for %r: HTTP %s", username, response.status_code)
        raise ADAuthError("AD 帳號或密碼錯誤。", rejected=True)
    if response.status_code in (401, 403):
        logger.error("AD verification API rejected the API account: HTTP %s", response.status_code)
        raise ADAuthError("AD 驗證服務拒絕本系統的連線帳號，請聯絡系統管理者。")
    logger.warning("AD verification API error: HTTP %s", response.status_code)
    raise ADAuthError("AD 驗證服務回應異常，請稍後再試。")
