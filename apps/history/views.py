import logging
from functools import wraps

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_GET, require_POST

from apps.accounts.models import platform_user_of
from apps.accounts.permissions import can_manage_history
from config.db_errors import describe

from .catalog import record_row, records, visible_records
from .export import ExportError, build_workbook, export_filename, parse_rows
from .forms import HistoryRecordForm
from .models import CoilImage, HistoryRecord

logger = logging.getLogger(__name__)


def manager_api(view):
    """JSON endpoints for the main page's history dialog; only signed-in platform users may write."""
    @require_POST
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not can_manage_history(request.user):
            return JsonResponse({"message": "請先以 AD 帳號登入才能變更歷史數據；帳號若已停用，請聯絡系統管理者。"},
                                status=403)
        return view(request, *args, **kwargs)
    return wrapped


def own_record(request, pk):
    """Other people's records answer 404, exactly like records that do not exist."""
    return get_object_or_404(visible_records(request.user), pk=pk)


def row_response(pk, **extra):
    return JsonResponse({"record": record_row(records().get(pk=pk)), **extra})


def form_errors(form, status=400):
    errors = {field: [str(message) for message in messages] for field, messages in form.errors.items()}
    message = "；".join(errors.pop("__all__", [])) or "請修正標示的欄位後再儲存。"
    return JsonResponse({"message": message, "errors": errors}, status=status)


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
        form.add_error("model", "此機型名稱已被使用（可能是其他量測人員的紀錄），請改用其他名稱或編輯自己的既有資料；未寫入任何資料。")
        return
    form.add_error(None, "資料庫拒絕儲存，未寫入任何資料" + database_reason(error) +
                   "。多半是資料庫結構與程式版本不一致，請執行 python manage.py migrate 後重試。")


@manager_api
def record_save(request, pk=None):
    item = own_record(request, pk) if pk else None
    form = HistoryRecordForm(request.POST, request.FILES, instance=item)
    if not form.is_valid():
        return form_errors(form)
    record = save_record(request, form)
    if record is None:
        return form_errors(form, status=409 if "model" in form.errors else 500)
    return row_response(record.pk, created=item is None, added_images=len(form.images_data))


@manager_api
def record_delete(request, pk):
    item = own_record(request, pk)
    item.delete()
    return JsonResponse({"deleted": pk, "model": item.model})


@manager_api
def image_delete(request, pk, image_pk):
    own_record(request, pk)
    image = get_object_or_404(CoilImage.objects.defer("data"), pk=image_pk, record_id=pk)
    image.delete()
    HistoryRecord.objects.filter(pk=pk).update(updated_by=platform_user_of(request.user), updated_at=timezone.now())
    return row_response(pk)


@require_GET
def image(request, pk):
    # Coil drawings and documents are as private as their record: only its measurer may fetch them.
    # Images are shown inline; documents are never previewed, only downloaded.
    item = get_object_or_404(CoilImage, pk=pk, record__in=visible_records(request.user).order_by())
    response = HttpResponse(bytes(item.data), content_type=item.content_type)
    if not item.is_image or "download" in request.GET:
        response["Content-Disposition"] = content_disposition_header(True, item.filename or f"file-{item.pk}")
    response["Cache-Control"] = "private, max-age=3600"
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'"
    return response


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@require_POST
def export(request):
    # The page posts the filtered rows in display order together with the Rx / Charger efficiencies it
    # looked up from the IC curves; all other values come from the database, limited to the user's own records.
    try:
        content = build_workbook(parse_rows(request.POST.get("rows")), request.user)
    except ExportError as error:
        return HttpResponse(str(error), status=400, content_type="text/plain; charset=utf-8")
    response = HttpResponse(content, content_type=XLSX)
    response["Content-Disposition"] = content_disposition_header(True, export_filename())
    response["Cache-Control"] = "no-store"
    return response
