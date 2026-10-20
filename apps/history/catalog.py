from django.db.models import Prefetch
from django.urls import reverse

from .models import CoilImage, HistoryRecord


def records():
    return HistoryRecord.objects.select_related("rx_ic", "charger_ic", "measured_by").prefetch_related(
        Prefetch("images", queryset=CoilImage.objects.only("id", "record_id", "order")))


def record_row(item, show_images):
    """One history-tab row. Image URLs are only exposed to signed-in, active users."""
    images = list(item.images.all())
    return {
        "id": item.pk, "model": item.model, "group": item.group,
        # The measurer's platform user ID is public; only coil drawings need sign-in.
        "measuredBy": item.measured_by.public_id if item.measured_by else None,
        "rxKey": item.rx_ic.code if item.rx_ic else None,
        "rxName": item.rx_ic.model_number if item.rx_ic else "",
        "chKey": item.charger_ic.code if item.charger_ic else None,
        "chName": item.charger_ic.model_number if item.charger_ic else "",
        "capacity": item.capacity_mah, "voltage": item.voltage_v, "crate": item.c_rate,
        "currentA": item.current_a, "powerW": item.power_w, "chargeTime": item.charge_time,
        "shield": item.shield, "ls": item.ls_uh, "q": item.q_value, "dcr": item.dcr_mohm,
        "coilEff": item.coil_eff_pct,
        "size": item.size, "coilType": item.coil_type, "notes": item.notes,
        "imageCount": len(images),
        "images": [reverse("history:image", args=[image.pk]) for image in images] if show_images else [],
        "imageIds": [image.pk for image in images] if show_images else [],
    }


def can_view_images(user):
    return bool(user.is_authenticated and user.is_active)


def history_catalog(user):
    show_images = can_view_images(user)
    return [record_row(item, show_images) for item in records()]
