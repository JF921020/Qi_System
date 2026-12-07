from django.db.models import Prefetch, Q
from django.urls import reverse

from apps.accounts.models import platform_user_of
from apps.accounts.permissions import can_manage_history

from .models import CoilImage, HistoryRecord


def records():
    return HistoryRecord.objects.select_related("rx_ic", "charger_ic", "measured_by").prefetch_related(
        Prefetch("images", queryset=CoilImage.objects.only("id", "record_id", "order", "content_type", "filename", "size")))


def visible_records(user):
    """History records are private: only the person who measured a model can see or change it.

    Records without a measurer (created before measurers were tracked) stay open to every signed-in
    platform user. Guests and disabled accounts see nothing.
    """
    if not can_manage_history(user):
        return records().none()
    account = platform_user_of(user)
    mine = Q(measured_by__isnull=True)
    if account is not None:
        mine |= Q(measured_by=account)
    return records().filter(mine)


def record_row(item):
    """One history-tab row; only ever built for records the viewer may see."""
    attachments = list(item.images.all())
    images = [file for file in attachments if file.is_image]
    documents = [file for file in attachments if not file.is_image]
    return {
        "id": item.pk, "model": item.model,
            "measuredByName": item.measured_by.username if item.measured_by else "",
        "measuredBy": item.measured_by.public_id if item.measured_by else None,
        "rxKey": item.rx_ic.code if item.rx_ic else None,
        "rxName": item.rx_ic.model_number if item.rx_ic else "",
        "chKey": item.charger_ic.code if item.charger_ic else None,
        "chName": item.charger_ic.model_number if item.charger_ic else "",
        "capacity": item.capacity_mah, "voltage": item.voltage_v, "crate": item.c_rate,
        "currentA": item.current_a, "powerW": item.power_w, "chargeTime": item.charge_time,
        "shield": item.shield, "ls": item.ls_uh, "q": item.q_value, "dcr": item.dcr_mohm,
        "coilEff": item.coil_eff_pct,
        "size": item.size, "coilType": item.coil_type,
        "imageCount": len(images),
        "images": [reverse("history:image", args=[image.pk]) for image in images],
        "imageIds": [image.pk for image in images],
        # PDF / Office documents: download only, never previewed.
        "files": [{"id": file.pk, "name": file.filename or f"檔案 {file.pk}", "size": file.size,
                   "url": reverse("history:image", args=[file.pk])} for file in documents],
    }


def history_catalog(user):
    return [record_row(item) for item in visible_records(user)]
