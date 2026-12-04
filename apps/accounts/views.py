from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_not_required, login_required
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponseRedirect
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from . import ad
from .models import PERMISSIONS, PlatformUser
from .permissions import is_top_admin
from .services import resolve_ad_user


def safe_next(request, url):
    # Only site paths ("/ics/rx/"); a bare word such as "foo" or a foreign URL goes to the home page.
    if url and url.startswith("/") and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()},
                                                                    require_https=request.is_secure()):
        return url
    return resolve_url(settings.LOGIN_REDIRECT_URL)


AD_FAILURE_WINDOW = 15 * 60  # seconds


def ad_failure_keys(request, key):
    return (f"ad-login-fail:user:{key}", f"ad-login-fail:ip:{request.META.get('REMOTE_ADDR', '')}")


def ad_login_blocked(request, key):
    user_key, ip_key = ad_failure_keys(request, key)
    limit = settings.AD_LOGIN_MAX_FAILURES
    return limit > 0 and (cache.get(user_key, 0) >= limit or cache.get(ip_key, 0) >= limit * 4)


def record_ad_failure(request, key):
    for cache_key in ad_failure_keys(request, key):
        cache.add(cache_key, 0, AD_FAILURE_WINDOW)
        try:
            cache.incr(cache_key)
        except ValueError:  # expired between add and incr
            cache.set(cache_key, 1, AD_FAILURE_WINDOW)


def ad_login_page(request, error=None, status=200, next_url="", ad_username=""):
    return render(request, "registration/login.html", {
        "title": "登入", "next": next_url, "ad_username": ad_username, "error": error,
        "ad_configured": ad.is_configured(),
    }, status=status)


@login_not_required
@require_http_methods(["GET"])
def login_view(request):
    """The only sign-in: the company AD account form."""
    if not ad.is_configured():
        return ad_login_page(request, "尚未設定 AD 認證服務，請聯絡系統管理者。", 503,
                             next_url=request.GET.get("next", ""))
    return ad_login_page(request, next_url=request.GET.get("next", ""))


@login_not_required
@require_http_methods(["GET", "POST"])
@sensitive_post_parameters("password")
@sensitive_variables("password")
def ad_login(request):
    if request.method == "GET":
        return login_view(request)
    username = request.POST.get("username", "").strip()
    password = request.POST.get("password", "")
    next_url = safe_next(request, request.POST.get("next"))
    raw_next = request.POST.get("next", "")

    def fail(message, status):
        return ad_login_page(request, message, status, next_url=raw_next, ad_username=username[:ad.MAX_USERNAME_LENGTH])

    if not ad.is_configured():
        return fail("尚未設定 AD 認證服務，請聯絡系統管理者。", 503)
    key = ad.normalize_username(username)
    if not key or not password:
        return fail("請輸入 AD 帳號與密碼。", 400)
    if len(username) > ad.MAX_USERNAME_LENGTH or len(password) > ad.MAX_PASSWORD_LENGTH:
        return fail("帳號或密碼長度不正確。", 400)
    if ad_login_blocked(request, key):
        return fail("登入失敗次數過多，請 15 分鐘後再試。", 429)
    try:
        ad.verify_credentials(username, password)
    except ad.ADAuthError as error:
        if error.rejected:
            record_ad_failure(request, key)
            return fail(str(error), 403)
        return fail(str(error), 503)
    cache.delete(ad_failure_keys(request, key)[0])

    account, created = resolve_ad_user(username)
    if not account.is_active:
        return fail("此帳號已被最高管理員停用，請聯絡最高管理員。", 403)
    login(request, account.auth_user, backend="django.contrib.auth.backends.ModelBackend")
    messages.success(request, f"{'已建立平台帳號並' if created else '已'}以 AD 帳號 {account.ad_username} 登入"
                              f"（ID {account.public_id}）。")
    if account.is_top_admin:
        return redirect("accounts:permissions")  # the top administrator has no other page to go to
    # A plain redirect: redirect() would treat a bare word such as "foo" as a URL name and fail with HTTP 500.
    return HttpResponseRedirect(next_url)


def top_admin_required(view):
    @login_required
    def wrapped(request, *args, **kwargs):
        if not is_top_admin(request.user):
            raise PermissionDenied("僅最高管理員可管理使用者權限。")
        return view(request, *args, **kwargs)
    wrapped.__name__ = view.__name__
    return wrapped


@top_admin_required
@require_http_methods(["GET", "POST"])
def permissions_view(request):
    """The top administrator's only page: grant feature permissions and enable/disable accounts."""
    query = request.GET.get("q", "").strip()
    if request.method == "POST":
        account = get_object_or_404(PlatformUser.objects.select_related("auth_user"), pk=request.POST.get("account"))
        if account.auth_user.is_superuser:
            messages.error(request, "最高管理員帳號由伺服器設定（PLATFORM_SUPERUSER_AD_USERS）決定，無法在此變更。")
        else:
            for field, _, _ in PERMISSIONS:
                setattr(account, field, request.POST.get(field) == "on")
            account.is_active = request.POST.get("is_active") == "on"
            account.save()
            granted = "、".join(account.permission_labels) or "無"
            messages.success(request, f"已更新 {account.username}：{'啟用' if account.is_active else '停用'}，權限：{granted}。")
        return redirect(f"{request.path}?{urlencode({'q': query})}" if query else request.path)

    accounts = PlatformUser.objects.select_related("auth_user").order_by("-auth_user__is_superuser", "username")
    if query:
        accounts = accounts.filter(Q(username__icontains=query) | Q(ad_username__icontains=query)
                                   | Q(public_id__icontains=query))
    accounts = list(accounts)
    for account in accounts:
        account.flags = [(field, label, getattr(account, field)) for field, label, _ in PERMISSIONS]
    return render(request, "registration/permissions.html", {
        "title": "使用者權限管理", "accounts": accounts, "query": query, "permissions": PERMISSIONS,
    })
