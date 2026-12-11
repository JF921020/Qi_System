"""Train a coil model version from a historical Excel (or CSV) export.

The result uses exactly the same model_store format as the synthetic generator
(model.json, metadata.json, profile.json, metrics.json, prediction_input.example.json),
so predict.py serves it without any change. MAE comes from row-wise leave-one-out
validation against the efficiency column of the file.
"""
import csv
import hashlib
import math
from pathlib import Path
import re
import shutil
from zipfile import ZipFile

try:
    from . import coil_models as core
    from .unified_models import Gateway, DERIVED, MIN_EXCEL_ROWS, accuracy_block, strict_read
except ImportError:
    import coil_models as core
    from unified_models import Gateway, DERIVED, MIN_EXCEL_ROWS, accuracy_block, strict_read

MAX_ROWS = 500
SCENARIO = {'k_used': 'k', 'QTx': 'QTx', 'freq': 'frequency_kHz'}
FIELDS = (
    'coilX', 'coilY', 'coilT', 'coilX1', 'coilY1', 'coilR', 'coilR1', 'wireD', 'strands', 'turns',
    'shieldX', 'shieldY', 'shieldT', 'edgeWrap', 'gapInput', 'leadL', 'stripL', 'edgeX', 'edgeY',
    'ambientTemp', 'freq', 'rxL', 'rxACR', 'rxR', 'k_used', 'QTx',
)
# Column titles of the platform's historical export (two header rows) and common spellings.
ALIASES = {
    '機型': 'history_model', '尺寸': 'history_size',
    'Ls (μH)': 'rxL', 'Ls (uH)': 'rxL', 'L (uH)': 'rxL',
    'DCR (mΩ)': 'rxR', 'DCR (mOhm)': 'rxR', 'ACR (mΩ)': 'rxACR', 'ACR (mOhm)': 'rxACR',
    '線圈效率 (%)': 'reference_efficiency_pct', 'reference_efficiency_pct': 'reference_efficiency_pct',
    'coil_model': 'coil_model', '型號': 'coil_model',
}
SIZE = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*[xX×*＊]\s*(\d+(?:\.\d+)?)(?:\s*[xX×*＊]\s*(\d+(?:\.\d+)?))?\s*(?:mm)?\s*$')
ACCEPTED = set(FIELDS) | set(ALIASES.values())


class DataError(ValueError):
    """The file cannot be used for training; the message lists every problem found."""


def _key(title):
    title = str(title or '').strip()
    return ALIASES.get(title, title if title in ACCEPTED else None)


def _number(value):
    if isinstance(value, bool):
        raise ValueError
    if isinstance(value, str):
        value = value.strip().rstrip('%').strip()
    number = float(value)
    if not math.isfinite(number):
        raise ValueError
    return number


def _finish_row(row):
    size = SIZE.fullmatch(str(row.get('history_size', '')))
    if size:
        for key, value in zip(('coilX', 'coilY', 'coilT'), size.groups()):
            if value is not None and key not in row:
                row[key] = float(value)
    return row


def read_rows(path):
    """Rows of {field: value, '_row': n} from .xlsx/.xlsm or .csv; headers may be the history export's two rows."""
    path = Path(path)
    if not path.is_file():
        raise DataError(f'找不到訓練檔：{path}')
    if path.suffix.lower() == '.csv':
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.reader(handle)
            header = next(reader, [])
            keys = [_key(h) for h in header]
            if 'reference_efficiency_pct' not in keys:
                raise DataError('CSV 缺少效率欄（線圈效率 (%) 或 reference_efficiency_pct）。')
            rows = []
            for number, cells in enumerate(reader, 2):
                if not any(c.strip() for c in cells):
                    continue
                row = {'_row': number}
                for key, value in zip(keys, cells):
                    if key and value.strip():
                        row[key] = value.strip()
                rows.append(_finish_row(row))
            return rows
    try:
        from openpyxl import load_workbook
    except ImportError as error:
        raise RuntimeError('讀取 Excel 需要 openpyxl：python -m pip install -r requirements.txt') from error
    try:
        with ZipFile(path) as archive:
            if sum(member.file_size for member in archive.infolist()) > 64 * 1024 ** 2:
                raise DataError('Excel 解壓後超過 64 MB。')
        book = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except DataError:
        raise
    except Exception as error:
        raise DataError('無法讀取這個 Excel 檔。') from error
    try:
        sheet = book['歷史數據'] if '歷史數據' in book.sheetnames else book.worksheets[0]
        iterator = sheet.iter_rows(values_only=False)
        first = next(iterator, ())
        history = any(cell.value == '機型' for cell in first)
        second = next(iterator, ()) if history else ()
        headers = {}
        for index, cell in enumerate(first):
            sub = second[index].value if index < len(second) else None
            key = _key(sub if sub is not None else cell.value)
            if key:
                if key in headers.values():
                    raise DataError(f'欄位「{key}」重複出現。')
                headers[index] = key
        if 'reference_efficiency_pct' not in headers.values():
            raise DataError('Excel 缺少效率欄（線圈效率 (%) 或 reference_efficiency_pct）。')
        rows = []
        for number, cells in enumerate(iterator, 3 if history else 2):
            if not any(cell.value is not None for cell in cells):
                continue
            row = {'_row': number}
            for index, key in headers.items():
                cell = cells[index] if index < len(cells) else None
                value = cell.value if cell is not None else None
                if value is None or (isinstance(value, str) and not value.strip()):
                    continue
                if key == 'reference_efficiency_pct' and isinstance(value, (int, float)) and not isinstance(value, bool) \
                        and '%' in (cell.number_format or ''):
                    value = value * 100
                row[key] = value
            rows.append(_finish_row(row))
        return rows
    finally:
        book.close()


def active_profile(gateway, coil):
    folder = gateway.bound_folder(coil)
    return (folder / 'profile.json') if folder else (gateway.root / 'profiles' / f'{coil}.json')


def prepare(coil, rows, profile, *, fill=True):
    """Turn file rows into model features and labels; collect every problem before failing."""
    p = profile
    names = core.feature_names(p)
    raw = [n for n in names if n not in DERIVED and n not in SCENARIO]
    nominal = core.nominal_geometry(p)
    electrical_nominal = {'rxACR': p['electrical']['ACR0_mOhm'], 'rxR': p['electrical']['DCR_nominal_mOhm']}
    issues, prepared, filled = [], [], {}
    if len(rows) < MIN_EXCEL_ROWS:
        issues.append(f'至少需要 {MIN_EXCEL_ROWS} 筆資料，檔案只有 {len(rows)} 筆。')
    if len(rows) > MAX_ROWS:
        issues.append(f'最多 {MAX_ROWS} 筆資料，檔案有 {len(rows)} 筆。')
    for row in rows:
        where = f'第 {row["_row"]} 列'
        row_issues, values, row_filled = [], {}, []
        if row.get('coil_model') not in (None, coil):
            row_issues.append(f'{where}：型號 {row.get("coil_model")} 與 --coil {coil} 不同。')
        try:
            reference = _number(row.get('reference_efficiency_pct'))
            if not 0 < reference <= 100:
                raise ValueError
        except (TypeError, ValueError):
            row_issues.append(f'{where}：效率欄必須是 0～100 的數字。')
            reference = None
        for name in raw:
            given = row.get(name)
            if given is not None:
                try:
                    values[name] = _number(given)
                except (TypeError, ValueError):
                    row_issues.append(f'{where}：{name} 不是數字。')
                    continue
                item = p['geometry'].get(name)
                if item is not None and not item['sample']:
                    # Fixed in this coil's scenario: accept rounding of the stored value, then use it exactly.
                    if not math.isclose(values[name], item['value'], rel_tol=1e-6, abs_tol=1e-6):
                        row_issues.append(f'{where}：{name}={values[name]:g} 與此型號固定值 {item["value"]:g} 不同。')
                    values[name] = item['value']
                continue
            if name in p['geometry'] and not p['geometry'][name]['sample']:
                values[name] = nominal[name]          # fixed in this coil's scenario
            elif name == 'rxL':
                row_issues.append(f'{where}：缺少電感 Ls (rxL)。')
            elif fill and name in nominal:
                values[name] = nominal[name]; row_filled.append(name)
            elif fill and electrical_nominal.get(name) is not None:
                values[name] = electrical_nominal[name]; row_filled.append(name)
            else:
                row_issues.append(f'{where}：缺少 {name}。')
        for name, key in SCENARIO.items():
            if row.get(name) is not None:
                try:
                    same = math.isclose(_number(row[name]), p['simulation'][key], rel_tol=1e-6, abs_tol=1e-6)
                except (TypeError, ValueError):
                    same = False
                if not same:
                    row_issues.append(f'{where}：{name} 與此型號固定情境 {p["simulation"][key]} 不同。')
        if not row_issues:
            try:
                geometry = {k: values[k] for k in raw if k not in ('rxL', 'rxACR', 'rxR')}
                features = core.derived(geometry, values['rxL'], values['rxACR'], p, values.get('rxR'))
                features = {k: features[k] for k in names}
                core.validate_input({'coil_model': coil, 'features': features}, p, check_limits=False)
                formula = core.efficiency(features['k_used'], features['QTx'], features['Qrx'])
            except (ValueError, KeyError, ArithmeticError) as error:
                row_issues.append(f'{where}：{error}')
        if row_issues:
            issues.extend(row_issues)
            continue
        for name in row_filled:
            filled[name] = filled.get(name, 0) + 1
        prepared.append({'sample_id': f'{coil}-ROW-{row["_row"]:04d}', 'coil_model': coil, 'data_kind': 'excel_reference',
                         'source_row': row['_row'], **features, 'formula_efficiency_percent': formula,
                         'reference_efficiency_percent': reference, 'delta_reference_pp': reference - formula,
                         'filled_from_profile': row_filled})
    if issues:
        shown = issues[:30] + ([f'……另有 {len(issues) - 30} 個問題'] if len(issues) > 30 else [])
        raise DataError('訓練資料有問題，沒有訓練：\n' + '\n'.join(shown))
    return prepared, filled


def train(coil, data_path, *, reference_source, measured=False, fill=True, run_id, root=None, activate=False, estimators=None):
    """Train one version from a file; returns the summary (and registers it when activate=True)."""
    gateway = Gateway(root) if root else Gateway()
    entry = gateway.entry(coil)
    if entry['kind'] != 'independent_delta':
        raise ValueError(coil + ' is not an independent model')
    if not isinstance(reference_source, str) or not reference_source.strip():
        raise ValueError('請用 --reference-source 寫明效率欄的來源（例如：實測、廠商模擬、平台預測值）。')
    profile_path = active_profile(gateway, coil)
    p = strict_read(profile_path)
    data_path = Path(data_path)
    rows, filled = prepare(coil, read_rows(data_path), p, fill=fill)
    folder = gateway.root / 'runs' / run_id / coil
    if folder.exists():
        raise FileExistsError('同名訓練紀錄已存在，請換 --run-id：' + str(folder))
    folder.mkdir(parents=True)
    shutil.copyfile(profile_path, folder / 'profile.json')
    core.write(folder / 'training_data.json', rows)
    core.csvout(folder / 'training_data.csv', [{k: (','.join(v) if isinstance(v, list) else v) for k, v in r.items()} for r in rows])
    names = core.feature_names(p)
    np, Reg = core.dependencies()
    params = core.read(gateway.root / 'model_parameters.json')
    if estimators is not None:
        params['n_estimators'] = estimators
    X = np.array([[r[k] for k in names] for r in rows], dtype=float)
    base = np.array([r['formula_efficiency_percent'] for r in rows])
    ref = np.array([r['reference_efficiency_percent'] for r in rows])
    d = ref - base
    n = len(rows)
    predictions, folds = [], []
    for i in range(n):
        tr = [j for j in range(n) if j != i]
        offset = float(d[tr].mean())
        model = Reg(**params, n_jobs=1)
        model.fit(X[tr], d[tr] - offset)
        delta = float(model.predict(X[i:i + 1])[0]) + offset
        predictions.append({'sample_id': rows[i]['sample_id'], 'source_row': rows[i]['source_row'], 'formula': float(base[i]),
                            'reference': float(ref[i]), 'delta_reference': float(d[i]), 'delta_prediction': delta,
                            'xgboost_corrected': float(base[i]) + delta, 'mean_delta_corrected': float(base[i]) + offset})
        folds.append({'test_id': rows[i]['sample_id'], 'train_ids': [rows[j]['sample_id'] for j in tr]})
    offset = float(d.mean())
    final = Reg(**params, n_jobs=1)
    final.fit(X, d - offset)
    final.save_model(folder / 'model.json')
    source_sha = hashlib.sha256(data_path.read_bytes()).hexdigest()
    metrics = {'coil_model': coil, 'n': n, 'loo_folds': n, 'data_kind': 'excel_reference', 'measured_validation': bool(measured),
               'reference_source': reference_source.strip(), 'source_file': data_path.name, 'source_sha256': source_sha,
               'filled_from_profile': filled,
               'formula': core.metrics(ref.tolist(), base.tolist()),
               'mean_delta': core.metrics(ref.tolist(), [r['mean_delta_corrected'] for r in predictions]),
               'xgboost_delta': core.metrics(ref.tolist(), [r['xgboost_corrected'] for r in predictions]),
               'parameters': params,
               'note': 'Row-wise leave-one-out against the file efficiency column. Hyperparameters inherited, not tuned. Final fit uses every row.'}
    accuracy_block(metrics)
    core.write(folder / 'metrics.json', metrics)
    core.write(folder / 'loo_folds.json', folds)
    core.csvout(folder / 'loo_predictions.csv', predictions)
    core.write(folder / 'metadata.json', {
        'coil_model': coil, 'version': p['version'], 'features': names, 'offset': offset,
        'profile_sha256': core.sha(folder / 'profile.json'), 'data_sha256': core.sha(folder / 'training_data.json'),
        'model_sha256': core.sha(folder / 'model.json'),
        'limits': {k: [float(X[:, j].min()), float(X[:, j].max())] for j, k in enumerate(names)},
        'data_kind': 'excel_reference'})
    core.write(folder / 'prediction_input.example.json', {'coil_model': coil, 'features': {k: rows[0][k] for k in names}})
    core.predict(folder, core.read(folder / 'prediction_input.example.json'))
    summary = {'coil_model': coil, 'run_folder': str(folder), 'rows': n, 'accuracy': accuracy_block(metrics),
               'activated': False, 'model_id': None}
    if activate:
        summary['model_id'] = gateway.register_run(folder)
        summary['activated'] = True
    return summary
