"""Adapt explicit ACP925 raw inputs to the unchanged 26-feature model."""
import math
import json
from pathlib import Path
from .models.acp925_v1 import engine as acp925_model

DERIVED = {'coil_area', 'aspect_ratio', 'Qrx', 'LQK_sim'}
MODEL_VERSION = 'acp925-synthetic-delta-lqk-v1'
WARNINGS = [
    '此為100筆合成資料訓練的ACP925線圈模擬模型，尚未驗證實測效率。',
    'k=0.75、QTx=21.35及額外損耗規則為本次情境／研究假設。',
    '不包含RX IC、Charger IC或系統效率；不可把此結果當成實測或訓練真值。',
    '磁片材料、收發間距／偏移與負載效應未獨立建模；通過欄位範圍不等於實際條件適用。',
]


def describe():
    schema = acp925_model.get_schema()
    return {
        'schema_version': 'acp925-raw-v1',
        'model_version': MODEL_VERSION,
        'model_id': MODEL_VERSION,
        'model_sha256': schema['model_sha256'],
        'coil_model': 'ACP925',
        'required_inputs': [dict(row, fixed_value=schema['fixed_features'].get(row['name']))
                            for row in schema['required_features'] if row['name'] not in DERIVED],
        'derived_fields': sorted(DERIVED), 'warnings': WARNINGS,
        'actual_efficiency_validated': False,
        'example_inputs': json.loads((Path(__file__).parent/'models/acp925_v1/example_inputs.json').read_text(encoding='utf-8')),
    }


def predict_request(data):
    result = {
        'schema_version': 'eff-predict-v1', 'request_id': None,
        'status': 'error', 'model_version': MODEL_VERSION,
        'physics_version': 'lqk-optimal-v1', 'feature_version': 'acp925-26-v1',
        'config_version': 'acp925-fixed-scenario-v1', 'script_version': 'platform-wrapper-v1',
        'prediction_kind': 'synthetic', 'actual_efficiency_validated': False,
        'coil_physics_efficiency_pct': None, 'coil_correction_pp': None,
        'coil_predicted_efficiency_pct': None, 'coil_predicted_efficiency_ratio': None,
        'derived_features': {}, 'warnings': list(WARNINGS),
    }
    def fail(status, reason, **extra):
        return dict(result, model_status=status, message=reason, **extra)
    if not isinstance(data, dict) or set(data) - {'request_id', 'model_id', 'coil_model', 'inputs'}:
        return fail('invalid_request', '僅接受request_id、model_id、coil_model、inputs。')
    rid = data.get('request_id')
    if not isinstance(rid, str) or not rid.strip() or len(rid) > 128:
        return fail('invalid_request', 'request_id須為1至128字元。')
    result['request_id'] = rid
    if data.get('model_id') != MODEL_VERSION:
        return fail('unsupported_model_version', '須指定已註冊的模型識別碼，不自動選用其他版本。')
    if data.get('coil_model') != 'ACP925':
        return fail('unsupported_coil_model', '此發布模型僅限ACP925，不提供其他型號的AI結果。')
    inputs = data.get('inputs')
    if not isinstance(inputs, dict):
        return fail('invalid_input', 'inputs須為數值物件。')
    required = [r['name'] for r in describe()['required_inputs']]
    missing = [n for n in required if n not in inputs]
    if missing:
        return fail('missing_features', '缺少必要欄位，不自動補值。', missing=missing)
    if set(inputs)-set(required):
        return fail('unknown_features', '不可傳入答案、額外欄位或覆寫衍生特徵。')
    for n, v in inputs.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return fail('invalid_input', n+'須為有限數值。')
    f = dict(inputs)
    if min(f['coilX'], f['coilY'], f['rxL'], f['rxACR'], f['freq'], f['QTx']) <= 0:
        return fail('invalid_input', '尺寸、L、ACR、頻率與QTx須大於0。')
    try:
        f['coil_area'] = f['coilX']*f['coilY']-(4-math.pi)*f['coilR']**2
        f['aspect_ratio'] = f['coilX']/f['coilY']
        f['Qrx'] = 2*math.pi*f['freq']*1e3*f['rxL']*1e-6/(f['rxACR']*1e-3)
        f['LQK_sim'] = f['k_used']**2*f['QTx']*f['Qrx']
    except (ArithmeticError, ValueError):
        return fail('invalid_input', '衍生特徵計算失敗。')
    if not all(math.isfinite(f[n]) for n in DERIVED):
        return fail('invalid_input', '衍生特徵不是有限數值。')
    # Recomputed float64 values can differ by one ULP from the stored CSV.
    # Reconcile only derived values within eight ULPs of a training endpoint;
    # never clip real out-of-domain inputs or extend the trained range.
    adjustments=[]
    for row in acp925_model.get_schema()['required_features']:
        n=row['name']
        if n not in DERIVED: continue
        v=f[n]
        for bound in (row['training_min'],row['training_max']):
            if (v < row['training_min'] or v > row['training_max']) and abs(v-bound) <= 8*math.ulp(bound):
                adjustments.append({'feature':n,'computed':v,'used':bound,'reason':'float64_roundoff'})
                f[n]=bound
                break
    prediction = acp925_model.predict(f)
    result['model_status'] = prediction['status']
    if prediction['status'] != 'synthetic_delta_correction':
        code = prediction['status']
        messages = {
            'invalid_geometry': '線圈尺寸不合理，請核對內外徑、圓角與繞線空間。',
            'invalid_electrical_input': '請核對電感、ACR、Q、頻率和耦合係數。',
            'invalid_model_output': '模型算出的修正效率超出 0–100%。',
            'runtime_error': '模型執行環境不可用，請檢查伺服器的推論套件。',
        }
        message = messages.get(code, f'模型拒絕推算（{code}）。')
        if code == 'inconsistent_derived_features':
            message = prediction.get('reason') or '欄位之間的計算關係不一致。'
        return fail(code, message, missing=prediction.get('missing', []))
    baseline = prediction['formula_efficiency_percent']
    delta = prediction['predicted_delta_percentage_points']
    corrected = prediction['corrected_efficiency_percent']
    order = [r['name'] for r in acp925_model.get_schema()['required_features']]
    result['warnings'].extend(prediction['geometry_assumption_warnings'])
    return dict(result, status='success', coil_physics_efficiency_pct=baseline,
                coil_correction_pp=delta, coil_predicted_efficiency_pct=corrected,
                coil_physics_efficiency_ratio=baseline/100, coil_correction_ratio=delta/100,
                coil_predicted_efficiency_ratio=corrected/100,
                raw_input_snapshot=dict(inputs), derived_features={n:f[n] for n in sorted(DERIVED)},
                model_input_snapshot={n:f[n] for n in order}, feature_order=order,
                outside_training_feature_ranges=prediction['outside_training_feature_ranges'],
                outside_configured_ranges=prediction['outside_configured_ranges'],
                outside_specification_ranges=prediction['outside_specification_ranges'],
                numeric_roundoff_adjustments=adjustments)
