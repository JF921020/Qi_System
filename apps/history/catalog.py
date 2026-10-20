from django.db.models import Prefetch
from django.urls import reverse

from .models import CoilImage, HistoryRecord


def history_catalog(user):
    """Rows for the history tab. Image URLs are only exposed to signed-in, active users."""
    show_images = bool(user.is_authenticated and user.is_active)
    records = HistoryRecord.objects.select_related("rx_ic", "charger_ic", "measured_by").prefetch_related(
        Prefetch("images", queryset=CoilImage.objects.only("id", "record_id", "order")))
    rows = []
    for item in records:
        rows.append({
            "id": item.pk, "model": item.model, "group": item.group,
            # Platform user IDs are only shown to signed-in users, like the coil drawings.
            "measuredBy": item.measured_by.public_id if show_images and item.measured_by else None,
            "rxKey": item.rx_ic.code if item.rx_ic else None,
            "rxName": item.rx_ic.model_number if item.rx_ic else "",
            "chKey": item.charger_ic.code if item.charger_ic else None,
            "chName": item.charger_ic.model_number if item.charger_ic else "",
            "capacity": item.capacity_mah, "voltage": item.voltage_v, "crate": item.c_rate,
            "currentA": item.current_a, "powerW": item.power_w, "chargeTime": item.charge_time,
            "shield": item.shield, "ls": item.ls_uh, "q": item.q_value, "dcr": item.dcr_mohm,
            "size": item.size, "coilType": item.coil_type, "notes": item.notes,
            "imageCount": len(item.images.all()),
            "images": [reverse("history:image", args=[image.pk]) for image in item.images.all()] if show_images else [],
        })
    return rows
