"""八款線圈模型的四項輸入名目值與其餘 22 項固定設定。

數值依「八款線圈：四項輸入與其餘22項固定設定草案」與
「八款線圈模型預設值、基準值與來源說明」（2026-11-10）。
None 表示該型號模型未使用此欄位，不送入（不是 0）。
"""

MODELS = ("ACP925", "ACP212", "ACP569", "ACP367", "BCP008", "BCP003", "BHC2504", "BHC2505")

# 效能計算頁「線圈型號」選單的預設型號
DEFAULT_MODEL = "ACP925"

# 四項輸入（coilX, coilY, coilT, rxL）的模擬基準；用於挑選最接近的型號。
NOMINAL_INPUTS = {
    "ACP925": {"coilX": 41.4, "coilY": 29.4, "coilT": 0.6, "rxL": 17.0},
    "ACP212": {"coilX": 31.0, "coilY": 43.0, "coilT": 0.5, "rxL": 18.0},
    "ACP569": {"coilX": 29.8, "coilY": 18.6, "coilT": 0.8, "rxL": 18.0},
    "ACP367": {"coilX": 28.2, "coilY": 24.35, "coilT": None, "rxL": 15.5},
    "BCP008": {"coilX": 25.48, "coilY": 34.594, "coilT": 0.6, "rxL": 16.0},
    "BCP003": {"coilX": 45.0, "coilY": 30.0, "coilT": 0.6, "rxL": 8.3},
    "BHC2504": {"coilX": 16.0, "coilY": 29.0, "coilT": 0.6, "rxL": 12.0},
    "BHC2505": {"coilX": 31.0, "coilY": 25.0, "coilT": 1.0, "rxL": 17.5},
}

_COLUMNS = MODELS
_TABLE = {
    "coilX1": (32.8, 10, 19, 17.82, 12, None, 4.7, 22),
    "coilY1": (20.8, 22, 5, 13.97, 21, None, 17.7, 16),
    "coilR": (12.8, 10.5, 8, 3.85, 10, None, 8, 10),
    "coilR1": (7.5, None, None, None, None, None, None, None),
    "wireD": (0.3, 0.3, 0.08, 0.3, 0.3, 0.3, 0.3, 0.08),
    "strands": (1, 2, 20, 1, 2, 2, None, 23),
    "turns": (13, 18, 22, 16, 17, 11, None, 16),
    "shieldX": (43.4, 43, 37, 34.3, 32, None, 32.5, 58.4),
    "shieldY": (31.4, 45.5, 20.5, 27.64, 45, None, 19, 32),
    "shieldT": (None, 0.4, 0.23, None, None, 0.35, 0.125, None),
    "edgeWrap": (None, None, 0.5, 0.2, None, None, None, 1),
    "gapInput": (None, 2.58, 1.3, 2, 0.7, 1.45, 1.9, 1.35),
    "leadL": (50, None, None, None, None, None, None, None),
    "stripL": (1.6, None, None, None, None, None, None, None),
    "edgeX": (1, None, None, None, None, None, None, None),
    "edgeY": (1, None, None, None, None, None, None, None),
    "ambientTemp": (25, None, None, None, None, None, None, None),
    "freq": (100,) * 8,
    "rxACR": (445.058959, 452.389342, 452.389342, 450, 402.12386, 185, 342.719199, 220.5),
    "rxR": (None, None, None, None, 175, 140, None, None),
    "k_used": (0.75,) * 8,
    "QTx": (21.35,) * 8,
}

# 型號預設值 → 效能計算頁參數（state 欄位）。選擇線圈型號時一併帶入；型號沒有值的欄位保留畫面原值。
PAGE_PRESET_FIELDS = {
    "coilR": "coilR",      # 圓角（繪圖用）
    "k_used": "kVal",      # k 耦合係數
    "shieldT": "ncT",      # 奈米晶厚度（疊層數改為自訂厚度）
    "rxR": "rxR",          # DCR 基準值
    "gapInput": "gapInput",
    "freq": "freq",
    "QTx": "qTx",
}


def page_presets(model):
    """回傳選擇該型號時要帶入效能計算頁的預設參數 {state 欄位: 值}。"""
    return {page: FIXED_SETTINGS[model][name] for name, page in PAGE_PRESET_FIELDS.items()
            if name in FIXED_SETTINGS[model]}


FIXED_SETTINGS = {
    model: {name: float(values[i]) for name, values in _TABLE.items() if values[i] is not None}
    for i, model in enumerate(_COLUMNS)
}
