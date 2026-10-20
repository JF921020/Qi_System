from pathlib import Path

from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts.models import platform_user_of
from apps.history.catalog import history_catalog
from apps.history.forms import HistoryRecordForm
from apps.ICmanage.catalog import database_catalog


@require_GET
def account_settings(request):
    return render(request, "main/account_settings.html", {
        "title": "帳號設定", "platform_user": platform_user_of(request.user),
    })


def index(request):
    curves, settings = database_catalog()
    scripts = (Path(__file__).parent / "static/main").glob("qi-tool-*.js")
    user = request.user
    can_manage = user.is_authenticated and user.is_active and user.is_staff
    return render(request, "main/index.html", {
        "curves": curves, "ic_settings": settings, "history": history_catalog(user),
        # Managers record the current calculation into the history database from a dialog on this page.
        "history_form": HistoryRecordForm(auto_id="hist_%s") if can_manage else None,
        "script_version": max(script.stat().st_mtime_ns for script in scripts),
    })
