"""以模型整合包推論線圈效率，並依四項輸入自動挑選最接近的線圈型號。

只接受效能計算頁「線圈 & 隔磁片尺寸參數」中的長 X外、寬 Y外、線圈厚度 coilT、感值 Ls；
其餘 22 項使用 coil_defaults.FIXED_SETTINGS（模型腳本鎖定的固定值以腳本的完整精度為準）。

挑選規則：
1. 候選：模型會接受這組輸入的型號。四項中被該型號鎖定為固定值的欄位，輸入必須等於固定值。
2. 距離：每個可自由輸入的欄位以 (輸入 − 名目值) ÷ 規格半寬 標準化後平方，對該型號使用的欄位取平均；
   規格半寬取 schema 的 lower/upper（或訓練範圍），沒有範圍時用名目值的 5%。鎖定且相符的欄位距離為 0。
3. 選距離最小者；同分依 coil_defaults.MODELS 的順序。
"""

import math
import threading

from .coil_defaults import FIXED_SETTINGS, MODELS, NOMINAL_INPUTS

INPUT_FIELDS = ("coilX", "coilY", "coilT", "rxL")
FALLBACK_HALF_WIDTH = 0.05

_lock = threading.Lock()
_state = None


class ModelUnavailable(RuntimeError):
    """模型套件（numpy / xgboost / scikit-learn）或模型檔無法載入。"""


def _same(value, fixed):
    return abs(value - fixed) <= 1e-6 * max(1.0, abs(fixed))


def _field_spec(field, nominal):
    lower = field.get("lower", field.get("training_min"))
    upper = field.get("upper", field.get("training_max"))
    if lower is not None and upper is not None and upper > lower:
        half = (upper - lower) / 2
    elif nominal:
        half = abs(nominal) * FALLBACK_HALF_WIDTH
    else:
        half = 1.0
    return {"used": bool(field.get("used_by_model")), "fixed": field.get("fixed_value"),
            "nominal": nominal, "half": half}


# 模型腳本以 xgboost.XGBRegressor 載入權重，XGBRegressor 需要 scikit-learn；
# 缺少時模型腳本只回「模型環境不可用」，所以在這裡先檢查，講清楚缺哪個套件。
REQUIRED_PACKAGES = (("numpy", "numpy"), ("xgboost", "xgboost"), ("sklearn", "scikit-learn"))


def _check_dependencies():
    import importlib

    missing = []
    for module, package in REQUIRED_PACKAGES:
        try:
            importlib.import_module(module)
        except ImportError:
            missing.append(package)
    if missing:
        raise ModelUnavailable(
            f"線圈模型缺少 Python 套件：{'、'.join(missing)}。請在平台的虛擬環境執行 pip install -r requirements.txt 後重新啟動。")


def _load():
    global _state
    if _state is not None:
        return _state
    with _lock:
        if _state is None:
            _check_dependencies()
            try:
                from .model_package.runtime.unified_models import Gateway
                gateway = Gateway()
                schemas = {model: gateway.describe(model) for model in MODELS}
            except Exception as error:  # 套件缺漏或模型檔損壞
                raise ModelUnavailable(f"線圈模型無法載入：{error}") from error
            specs, defaults = {}, {}
            for model, schema in schemas.items():
                catalog = {field["name"]: field for field in schema["field_catalog"]}
                specs[model] = {name: _field_spec(catalog.get(name, {}), NOMINAL_INPUTS[model][name])
                                for name in INPUT_FIELDS}
                # 草案值與腳本固定值一致；送出時採腳本的完整精度，避免浮點誤差被判為不符。
                fixed = dict(FIXED_SETTINGS[model])
                for name, field in catalog.items():
                    if name in fixed and field.get("fixed_value") is not None:
                        fixed[name] = field["fixed_value"]
                defaults[model] = fixed
            _state = (gateway, specs, defaults)
    return _state


def default_inputs(model):
    """回傳指定型號送入模型的 22 項預設欄位（不含四個使用者輸入）。"""
    return dict(_load()[2][model])


def rank_models(values):
    """回傳 [(距離, 型號, 實際送入的四項)]，由近到遠；不接受這組輸入的型號不列入。"""
    _, specs, _ = _load()
    ranked = []
    for order, model in enumerate(MODELS):
        terms, sent = [], {}
        for name in INPUT_FIELDS:
            spec = specs[model][name]
            if not spec["used"]:
                continue
            value = values[name]
            if spec["fixed"] is not None:
                if not _same(value, spec["fixed"]):
                    break
                sent[name] = spec["fixed"]
                terms.append(0.0)
            else:
                sent[name] = value
                terms.append(((value - spec["nominal"]) / spec["half"]) ** 2)
        else:
            ranked.append((sum(terms) / len(terms), order, model, sent))
    ranked.sort()
    return [(distance, model, sent) for distance, _, model, sent in ranked]


def parse_inputs(raw):
    """從 dict-like 取出四個欄位並轉成正的有限數值；錯誤時丟出 ValueError。"""
    values = {}
    for name in INPUT_FIELDS:
        text = raw.get(name)
        if text is None or str(text).strip() == "":
            raise ValueError(f"缺少 {name}")
        try:
            value = float(text)
        except (TypeError, ValueError):
            raise ValueError(f"{name} 必須是數字") from None
        if not math.isfinite(value) or value <= 0 or value > 1000:
            raise ValueError(f"{name} 必須介於 0 與 1000 之間")
        values[name] = value
    return values


def predict_coil_efficiency(values):
    """values 需含 INPUT_FIELDS；自動挑選型號後回傳整合包的推論結果 dict（另附 selection）。"""
    gateway, _, defaults = _load()
    ranked = rank_models(values)
    if not ranked:
        return {"status": "error", "message": "沒有任何線圈模型接受這組輸入"}
    distance, model, sent = ranked[0]
    try:
        result = gateway.predict({"request_id": "qi-system-coil", "coil_model": model,
                                  "inputs": {**defaults[model], **sent}})
    except Exception as error:
        raise ModelUnavailable(f"線圈模型推論失敗：{error}") from error
    result["selection"] = {
        "coil_model": model, "distance": distance,
        "ignored_inputs": [name for name in INPUT_FIELDS if name not in sent],
        "candidates": [{"coil_model": m, "distance": d} for d, m, _ in ranked],
    }
    return result
