"""以模型最終版（apps/prediction/model_package）推論線圈效率；使用者指定線圈型號時用該型號，未指定時依四項輸入自動挑選最接近的型號。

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
                gateway, specs, defaults = _read_schemas()
            except Exception as error:  # 套件缺漏或模型檔損壞
                raise ModelUnavailable(f"線圈模型無法載入：{error}") from error
            _state = (gateway, specs, defaults)
    return _state


def _read_schemas():
    """讀取各型號 schema，回傳 (gateway, specs, defaults)。只讀 schema 不需要 xgboost。"""
    from .model_package.runtime.unified_models import Gateway
    gateway = Gateway()
    specs, defaults = {}, {}
    for model in MODELS:
        catalog = {field["name"]: field for field in gateway.describe(model)["field_catalog"]}
        specs[model] = {name: _field_spec(catalog.get(name, {}), NOMINAL_INPUTS[model][name])
                        for name in INPUT_FIELDS}
        # 草案值與腳本固定值一致；送出時採腳本的完整精度，避免浮點誤差被判為不符。
        fixed = dict(FIXED_SETTINGS[model])
        for name, field in catalog.items():
            if name in fixed and field.get("fixed_value") is not None:
                fixed[name] = field["fixed_value"]
        defaults[model] = fixed
    return gateway, specs, defaults


def default_inputs(model):
    """回傳指定型號送入模型的 22 項預設欄位（不含四個使用者輸入）。"""
    return dict(_load()[2][model])


class ModelInputMismatch(ValueError):
    """指定的型號把某個輸入鎖定為固定值，但使用者輸入的值不同。"""


def _match(model, values, specs, strict=True):
    """回傳 (距離, 實際送入的四項, 被固定值取代的欄位)。

    strict=True（自動挑選）：輸入與該型號鎖定的固定值不符時丟出 ModelInputMismatch，該型號不列為候選。
    strict=False（使用者指定型號）：改以固定值送入模型照樣預測，並在第三個回傳值列出
    [{"field", "input", "used"}]，讓畫面提示該欄位未採用使用者輸入。
    """
    terms, sent, overridden = [], {}, []
    for name in INPUT_FIELDS:
        spec = specs[model][name]
        if not spec["used"]:
            continue
        value = values[name]
        if spec["fixed"] is not None:
            if not _same(value, spec["fixed"]):
                if strict:
                    raise ModelInputMismatch(f"{model} 的 {name} 固定為 {spec['fixed']:g}")
                overridden.append({"field": name, "input": value, "used": spec["fixed"]})
            sent[name] = spec["fixed"]
            terms.append(0.0)
        else:
            sent[name] = value
            terms.append(((value - spec["nominal"]) / spec["half"]) ** 2)
    return sum(terms) / len(terms), sent, overridden


def rank_models(values):
    """回傳 [(距離, 型號, 實際送入的四項)]，由近到遠；不接受這組輸入的型號不列入。"""
    _, specs, _ = _load()
    ranked = []
    for order, model in enumerate(MODELS):
        try:
            distance, sent, _ = _match(model, values, specs)
        except ModelInputMismatch:
            continue
        ranked.append((distance, order, model, sent))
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


INPUT_LABELS = {"coilX": "長 X外", "coilY": "寬 Y外", "coilT": "線圈厚度 coilT", "rxL": "感值 Ls"}
# 另外要求繞線空間 (外徑 − 內孔) ÷ 2 ≥ 匝數 × 線徑 的型號。舊版內嵌 ACP925 引擎有此檢查；
# 模型「最終版」的 ACP925 與其他七款同格式，只要求內孔小於外徑，所以目前沒有型號需要。
WINDING_CHECK_MODELS = frozenset()


def geometry_problems(model, sent, defaults):
    """四項輸入與該型號固定的內孔／圓角／繞線不相容時，回傳指出具體欄位與所需最小值的說明（list）。

    只說明原因，不調整使用者尺寸或固定值（系統規格書：不相容時指出具體欄位）。
    """
    fixed = defaults[model]
    winding = 0.0
    if model in WINDING_CHECK_MODELS and "turns" in fixed and "wireD" in fixed:
        winding = fixed["turns"] * fixed["wireD"]
    problems = []
    for name, inner_name in (("coilX", "coilX1"), ("coilY", "coilY1")):
        if name not in sent or inner_name not in fixed:
            continue
        inner, value = fixed[inner_name], sent[name]
        need = inner + 2 * winding
        if value <= inner or value < need - 1e-9:
            detail = f"內孔 {inner:g} mm" + (
                f" + 2 × {fixed['turns']:g} 匝 × {fixed['wireD']:g} mm 繞線" if winding else "")
            relation = "至少需" if winding else "需大於"
            problems.append(f"{INPUT_LABELS[name]}{relation} {need:g} mm（{detail}），目前為 {value:g} mm")
    if "coilR" in fixed and "coilX" in sent and "coilY" in sent:
        limit = min(sent["coilX"], sent["coilY"]) / 2
        if fixed["coilR"] > limit + 1e-9:
            problems.append(f"圓角固定為 {fixed['coilR']:g} mm，長 X外與寬 Y外都需至少 {2 * fixed['coilR']:g} mm")
    return problems


def _spec_ranges(gateway):
    """各型號四項輸入的規格範圍 {型號: {欄位: (下限, 上限)}}；固定欄位上下限都等於固定值，不使用的欄位不列入。

    範圍取 schema 的 lower/upper，沒有時用訓練範圍。
    """
    ranges = {}
    for model in MODELS:
        catalog = {field["name"]: field for field in gateway.describe(model)["field_catalog"]}
        fields = {}
        for name in INPUT_FIELDS:
            field = catalog.get(name, {})
            if not field.get("used_by_model"):
                continue
            if field.get("fixed_value") is not None:
                fields[name] = (field["fixed_value"], field["fixed_value"])
                continue
            lower = field["lower"] if field.get("lower") is not None else field.get("training_min")
            upper = field["upper"] if field.get("upper") is not None else field.get("training_max")
            fields[name] = (lower, upper)
        ranges[model] = fields
    return ranges


def _limit_number(value):
    """上下限四捨五入到 6 位小數（遠小於欄位的 step），去掉浮點運算尾數。"""
    return None if value is None else round(float(value), LIMIT_DECIMALS)


LIMIT_DECIMALS = 6


def input_limits():
    """效能計算頁四項輸入的上下限：{型號: {欄位: {"min", "max", "min_inclusive", "fixed", "reason"}}}。

    一律以上下限限制（不設唯讀）：
    - 模型固定的欄位：上下限都等於固定值（fixed=True）。
    - 其他欄位：型號規格範圍；下限再與幾何下限取較嚴者（模型會以尺寸不合理拒絕推算的邊界，
      與 geometry_problems() 同一套規則：外長／外寬需大於內孔）。
    schema 讀不到時只回傳幾何下限。
    """
    try:
        gateway, _, defaults = _load()
    except ModelUnavailable:
        try:
            gateway, _, defaults = _read_schemas()
        except Exception:
            gateway, defaults = None, FIXED_SETTINGS
    ranges = _spec_ranges(gateway) if gateway is not None else {model: {} for model in MODELS}
    limits = {}
    for model in MODELS:
        fixed = defaults[model]
        geometric = {}
        winding = 0.0
        if model in WINDING_CHECK_MODELS and "turns" in fixed and "wireD" in fixed:
            winding = fixed["turns"] * fixed["wireD"]
        for name, inner_name in (("coilX", "coilX1"), ("coilY", "coilY1")):
            if inner_name not in fixed:
                continue
            inner = fixed[inner_name]
            reason = f"內孔 {inner:g} mm" + (
                f" + 2 × {fixed['turns']:g} 匝 × {fixed['wireD']:g} mm 繞線" if winding else "")
            geometric[name] = (round(inner + 2 * winding, LIMIT_DECIMALS), bool(winding), reason)
            if model in WINDING_CHECK_MODELS and "coilR" in fixed and 2 * fixed["coilR"] > geometric[name][0]:
                geometric[name] = (round(2 * fixed["coilR"], LIMIT_DECIMALS), True, f"圓角固定為 {fixed['coilR']:g} mm")
        fields = {}
        for name in INPUT_FIELDS:
            # 規格範圍由腳本以浮點運算得出（例：18.6 − 0.2 = 18.400000000000002），先去掉尾數；
            # 否則瀏覽器 number 欄位的 min 比畫面上的 18.4 略大，按上鍵會一直被拉回 18.4。
            lower, upper = (_limit_number(v) for v in ranges[model].get(name, (None, None)))
            if lower is not None and lower == upper:
                fields[name] = {"min": lower, "max": upper, "min_inclusive": True, "fixed": True,
                                "reason": "模型固定值"}
                continue
            rule = {"min": lower, "max": upper, "min_inclusive": True, "fixed": False, "reason": "型號規格範圍"}
            if name in geometric:
                need, inclusive, reason = geometric[name]
                if lower is None or need > lower or (need == lower and not inclusive):
                    rule.update(min=need, min_inclusive=inclusive, reason=reason)
            if rule["min"] is not None or rule["max"] is not None:
                fields[name] = rule
        limits[model] = fields
    return limits


def predict_coil_efficiency(values, model=None):
    """values 需含 INPUT_FIELDS；model 為指定的線圈型號，None 時自動挑選最接近的型號。

    回傳模型的推論結果 dict（另附 selection）。指定型號時，輸入與該型號鎖定的固定值不符的欄位
    改用固定值照樣預測，並列在 selection["fixed_overrides"]；超出規格／訓練範圍的數值也照樣預測，
    由結果的 outside_* 欄位標示。
    """
    gateway, specs, defaults = _load()
    overridden = []
    if model is not None:
        if model not in MODELS:
            raise ValueError(f"不支援的線圈型號：{model}")
        distance, sent, overridden = _match(model, values, specs, strict=False)
        ranked = [(distance, model, sent)]
    else:
        ranked = rank_models(values)
        if not ranked:
            return {"status": "error", "message": "沒有任何線圈模型接受這組輸入"}
        distance, model, sent = ranked[0]
    try:
        result = gateway.predict({"request_id": "qi-system-coil", "coil_model": model,
                                  "inputs": {**defaults[model], **sent}})
    except Exception as error:
        raise ModelUnavailable(f"線圈模型推論失敗：{error}") from error
    if result.get("status") != "success":
        problems = geometry_problems(model, sent, defaults)
        if problems:
            # 模型以尺寸不合理拒絕推算時，改成指出要調整的欄位與最小值
            result["message"] = f"{model} 的線圈尺寸放不下固定的內孔與繞線：" + "；".join(problems)
            result["geometry_problems"] = problems
    if result.get("status") == "success":
        # A-04：模型最終版的預測結果自帶 accuracy（啟用版本 metrics.json 的留一驗證 MAE 與 statement_zh）；
        # 沒有精度聲明時不回傳效率。
        if not (result.get("accuracy") or {}).get("statement_zh"):
            raise ModelUnavailable(f"{model} 的預測結果沒有精度聲明（accuracy）")
    result["selection"] = {
        "coil_model": model, "distance": distance,
        "ignored_inputs": [name for name in INPUT_FIELDS if name not in sent],
        "fixed_overrides": overridden,
        "candidates": [{"coil_model": m, "distance": d} for d, m, _ in ranked],
    }
    return result
