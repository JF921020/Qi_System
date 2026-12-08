from pathlib import Path

from django.shortcuts import render
from django.views.decorators.http import require_GET

from apps.accounts.models import platform_user_of
from apps.accounts.permissions import can_manage_history
from apps.history.catalog import history_catalog
from apps.history.forms import HistoryRecordForm
from apps.ICmanage.catalog import database_catalog
from apps.prediction.coil_defaults import DEFAULT_MODEL, MODELS, NOMINAL_INPUTS, page_presets
from apps.prediction.service import input_limits


@require_GET
def account_settings(request):
    return render(request, "main/account_settings.html", {
        "title": "帳號設定", "platform_user": platform_user_of(request.user),
    })


@require_GET
def index(request):
    curves, settings = database_catalog()
    scripts = (Path(__file__).parent / "static/main").glob("qi-tool-*.js")
    user = request.user
    can_manage = can_manage_history(user)
    return render(request, "main/index.html", {
        "curves": curves, "ic_settings": settings, "history": history_catalog(user),
        # Signed-in platform users record the current calculation into the history database from a dialog on this page.
        "history_form": HistoryRecordForm(auto_id="hist_%s") if can_manage else None,
        # 線圈型號選單：每個型號附四項名目值（None 表示該型號不使用此欄位），選擇後由前端帶入輸入欄位。
        "coil_models": [{"name": model, **NOMINAL_INPUTS[model]} for model in MODELS],
        "default_coil_model": DEFAULT_MODEL,
        "coil_presets": {model: page_presets(model) for model in MODELS},
        # 線圈四項輸入的上下限（固定欄位上下限相同）：前端比照充電電流，超出時顯示紅字並停止計算。
        "coil_limits": input_limits(),
        "script_version": max(script.stat().st_mtime_ns for script in scripts),
    })
