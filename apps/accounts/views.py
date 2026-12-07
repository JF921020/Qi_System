from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required
from django.core.cache import cache
from django.http import HttpResponseRedirect
from django.shortcuts import render, resolve_url
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from . import ad
from .services import resolve_ad_user


def safe_next(request, url):
    # Only site paths ("/ics/rx/"); a bare word such as "foo" or a foreign URL goes to the home page.
    if url and url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                                                    require_https=request.is_secure()):
        return url
    return resolve_url(settings.LOGIN_REDIRECT_URL)


# ── Failed sign-in throttling (per account and per client address) ──

def _failure_keys(request, username):
    return (f"ad-login-fail:user:{username}", f"ad-login-fail:ip:{request.META.get('REMOTE_ADDR', '')}")


def login_blocked(request, username):
    limit = settings.AD_LOGIN_MAX_FAILURES
    if limit <= 0:
        return False
    user_key, ip_key = _failure_keys(request, username)
    return cache.get(user_key, 0) >= limit or cache.get(ip_key, 0) >= limit * 4


def record_failure(request, username):
    for key in _failure_keys(request, username):
        if not cache.add(key, 1, settings.AD_LOGIN_LOCK_SECONDS):
            try:
                cache.incr(key)
            except ValueError:  # expired between add() and incr()
                cache.set(key, 1, settings.AD_LOGIN_LOCK_SECONDS)


def clear_failures(request, username):
    cache.delete(_failure_keys(request, username)[0])


def login_page(request, error=None, status=200, username=""):
    return render(request, "registration/login.html", {
        "title": "登入", "next": request.POST.get("next") or request.GET.get("next", ""),
        "configured": ad.is_configured(), "error": error, "username": username,
    }, status=status)


@login_not_required
@never_cache
@csrf_protect
@sensitive_post_parameters("password")
@sensitive_variables("password")
@require_http_methods(["GET", "POST"])
def login_view(request):
    """The only sign-in: a company AD account checked by the AD verification API."""
    if request.method == "GET":
        return login_page(request)
    raw = request.POST.get("username", "")
    password = request.POST.get("password", "")
    username = ad.normalize_username(raw)
    shown = raw.strip()[:150]
    if not username or not password or len(password) > ad.MAX_PASSWORD_LENGTH:
        return login_page(request, "請輸入有效的 AD 帳號與密碼。", 400, shown)
    if login_blocked(request, username):
        return login_page(request, "登入失敗次數過多，請稍後再試。", 429, shown)
    try:
        ad.verify_credentials(username, password)
        account, created = resolve_ad_user(username)
    except ad.ADAuthError as error:
        if error.rejected:
            record_failure(request, username)
            return login_page(request, str(error), 403, shown)
        return login_page(request, str(error), 403 if "停用" in str(error) else 503, shown)
    clear_failures(request, username)
    login(request, account.auth_user, backend="django.contrib.auth.backends.ModelBackend")
    messages.success(request, f"{'已建立平台帳號並' if created else '已'}以 AD 帳號 {account.ad_username} "
                              f"登入（ID {account.public_id}）。")
    # A plain redirect: redirect() would treat a bare word such as "foo" as a URL name and fail with HTTP 500.
    return HttpResponseRedirect(safe_next(request, request.POST.get("next")))
