import logging

from django.http import JsonResponse
from django.views.decorators.http import require_GET

from . import service

logger = logging.getLogger(__name__)

OUTSIDE_KEYS = ("outside_configured_ranges", "outside_specification_ranges", "outside_training_feature_ranges")


@require_GET
def coil_efficiency(request):
    """GET ?coilX=&coilY=&coilT=&rxL= → 自動挑選最接近型號後，模型預測的線圈效率（%）。"""
    try:
        values = service.parse_inputs(request.GET)
    except ValueError as error:
        return JsonResponse({"status": "error", "message": str(error)}, status=400)
    try:
        result = service.predict_coil_efficiency(values)
    except service.ModelUnavailable as error:
        logger.exception("coil model unavailable")
        return JsonResponse({"status": "error", "message": str(error)}, status=503)
    if result.get("status") != "success":
        message = result.get("message") or "模型無法計算此組參數"
        return JsonResponse({"status": "error", "message": message, "missing": result.get("missing", [])}, status=422)
    # 只回報使用者可調整的四個欄位；衍生特徵（面積、Qrx…）超出範圍時由這四個欄位反映。
    outside = [name for name in service.INPUT_FIELDS
               if any(name in set(_names(result.get(key))) for key in OUTSIDE_KEYS)]
    return JsonResponse({
        "status": "success",
        "coil_model": result["selection"]["coil_model"],
        "selection": result["selection"],
        "model_id": result.get("model_id"),
        "coil_predicted_efficiency_pct": result.get("coil_predicted_efficiency_pct"),
        "coil_physics_efficiency_pct": result.get("coil_physics_efficiency_pct"),
        "coil_correction_pp": result.get("coil_correction_pp"),
        "outside_ranges": outside,
        "warnings": result.get("warnings", []),
    })


def _names(items):
    for item in items or []:
        if isinstance(item, dict):
            name = item.get("name") or item.get("field") or item.get("feature")
            if name:
                yield str(name)
        else:
            yield str(item)
