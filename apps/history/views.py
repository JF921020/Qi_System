import logging
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.db.models import Count, Max
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.accounts.models import platform_user_of
from config.db_errors import describe

from .forms import HistoryRecordForm
from .models import CoilImage, HistoryRecord

logger = logging.getLogger(__name__)
TITLE = "歷史數據"


def manager_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_active or not request.user.is_staff:
            raise PermissionDenied("僅管理者可變更歷史數據。")
        return view(request, *args, **kwargs)
    return wrapped


def render_page(request, template, **context):
    return render(request, f"history/{template}", {"title": TITLE, **context})


@manager_required
@require_GET
def record_list(request):
    items = HistoryRecord.objects.select_related("rx_ic", "charger_ic", "updated_by", "measured_by").annotate(
        image_count=Count("images"))
    return render_page(request, "record_list.html", items=items)


def save_record(request, form):
    """Save the record and its new images atomically; return the record or None on a database error."""
    user = platform_user_of(request.user)
    try:
        with transaction.atomic():
            record = form.save(commit=False)
            if record.pk is None:
                record.measured_by = user
            record.updated_by = user
            record.save()
            start = (record.images.aggregate(top=Max("order"))["top"] or 0) + 1
            CoilImage.objects.bulk_create(
                CoilImage(record=record, filename=name, data=content, content_type=content_type,
                          size=len(content), width=width, height=height, order=start + index, uploaded_by=user)
                for index, (name, content, content_type, width, height) in enumerate(form.images_data))
    except IntegrityError as error:
        logger.exception("歷史數據儲存失敗")
        add_save_error(form, error)
        return None
    return record


def database_reason(error):
    """Show only the database's error number and message, never the SQL."""
    code, message = describe(error)
    if code is not None:
        return f"（資料庫錯誤 {code}：{message}）"
    return f"（{message}）" if message else ""


def add_save_error(form, error):
    """Only blame a duplicate model when one actually exists; otherwise show the database's reason."""
    model = (form.cleaned_data.get("model") or "").strip()
    duplicate = HistoryRecord.objects.filter(model__iexact=model)
    if form.instance.pk:
        duplicate = duplicate.exclude(pk=form.instance.pk)
    if model and duplicate.exists():
        form.add_error("model", "此機型已存在，請編輯既有資料；未寫入任何資料。")
        return
    form.add_error(None, "資料庫拒絕儲存，未寫入任何資料" + database_reason(error) +
                   "。多半是資料庫結構與程式版本不一致，請執行 python manage.py migrate 後重試。")


@manager_required
@require_http_methods(["GET", "POST"])
def record_create(request):
    form = HistoryRecordForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid() and (record := save_record(request, form)):
        messages.success(request, f"已新增 {record.model}（{len(form.images_data)} 張圖片）；歷史數據分頁重新整理後即可看到。")
        return redirect("history:list")
    return render_page(request, "record_form.html", form=form, item=None)


@manager_required
@require_http_methods(["GET", "POST"])
def record_edit(request, pk):
    item = get_object_or_404(HistoryRecord, pk=pk)
    form = HistoryRecordForm(request.POST or None, request.FILES or None, instance=item)
    if request.method == "POST" and form.is_valid() and save_record(request, form):
        added = len(form.images_data)
        messages.success(request, f"已儲存 {item.model}" + (f"，新增 {added} 張圖片。" if added else "。"))
        return redirect("history:edit", pk=item.pk)
    images = item.images.defer("data")
    return render_page(request, "record_form.html", form=form, item=item, images=images)


@manager_required
@require_http_methods(["GET", "POST"])
def record_delete(request, pk):
    item = get_object_or_404(HistoryRecord, pk=pk)
    if request.method == "POST":
        item.delete()
        messages.success(request, f"已刪除 {item.model} 及其線圈圖片。")
        return redirect("history:list")
    return render_page(request, "record_delete.html", item=item, image_count=item.images.count())


@manager_required
@require_POST
def image_delete(request, pk, image_pk):
    image = get_object_or_404(CoilImage.objects.defer("data"), pk=image_pk, record_id=pk)
    image.delete()
    HistoryRecord.objects.filter(pk=pk).update(updated_by=platform_user_of(request.user), updated_at=timezone.now())
    messages.success(request, f"已刪除圖片 {image.filename or image.pk}。")
    return redirect("history:edit", pk=pk)


@require_GET
def image(request, pk):
    # Coil drawings come from supplier spec sheets: only signed-in, active users may read them.
    if not (request.user.is_authenticated and request.user.is_active):
        raise PermissionDenied("登入後才能檢視 Coil 圖面。")
    item = get_object_or_404(CoilImage, pk=pk)
    response = HttpResponse(bytes(item.data), content_type=item.content_type)
    response["Cache-Control"] = "private, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'"
    return response
