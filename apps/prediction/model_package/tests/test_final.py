"""最終版 tests. Each test works on a temporary copy, so the shipped models are never changed.

Run from the 最終版 folder:  python -m unittest -v tests/test_final.py
"""
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from runtime.unified_models import Gateway  # noqa: E402

COILS = ['ACP925', 'ACP212', 'ACP569', 'ACP367', 'BCP008', 'BCP003', 'BHC2504', 'BHC2505']


def run(folder, *args):
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUTF8='1')  # Windows consoles default to cp950
    result = subprocess.run([sys.executable, *args], cwd=folder, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', env=env)
    return result.returncode, result.stdout, result.stderr


class Shipped(unittest.TestCase):
    def test_every_model_ready_with_mae(self):
        gateway = Gateway(ROOT / 'runtime')
        for coil in COILS:
            with self.subTest(coil=coil):
                folder = gateway.bound_folder(coil)
                metrics = json.loads((folder / 'metrics.json').read_text(encoding='utf-8'))
                request = json.loads((ROOT / 'examples' / f'{coil}_request.json').read_text(encoding='utf-8'))
                result = gateway.predict(request)
                self.assertEqual(result['status'], 'success')
                self.assertEqual(result['accuracy']['ai_corrected']['mae_pp'], metrics['xgboost_delta']['mae_pp'])
                self.assertEqual(result['accuracy']['formula_only']['mae_pp'], metrics['formula']['mae_pp'])
                self.assertIn('MAE', result['accuracy']['statement_zh'])
                self.assertEqual(gateway.describe(coil)['accuracy'], result['accuracy'])

    def test_failed_prediction_has_no_accuracy(self):
        result = Gateway(ROOT / 'runtime').predict({'request_id': 'x', 'coil_model': 'ACP212', 'inputs': {}})
        self.assertEqual(result['status'], 'error')
        self.assertIsNone(result['accuracy'])


class Training(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / 'pkg'
        shutil.copytree(ROOT, self.folder, ignore=shutil.ignore_patterns('__pycache__', 'runs'))

    def tearDown(self):
        self.tmp.cleanup()

    def excel(self, name, rows):
        from openpyxl import Workbook
        book = Workbook()
        sheet = book.active
        sheet.append(['coil_model', 'coilX', 'coilY', 'Ls (μH)', '線圈效率 (%)'])
        for row in rows:
            sheet.append(row)
        path = Path(self.tmp.name) / name
        book.save(path)
        return path

    def test_excel_training_same_format_with_mae_and_rollback(self):
        rng = random.Random(7)
        rows = [['ACP212', 31 + rng.uniform(-.3, .3), 43 + rng.uniform(-.3, .3), 17 + rng.uniform(-.8, .8), 88 + rng.uniform(-.2, .2)]
                for _ in range(10)]
        data = self.excel('acp212.xlsx', rows)
        code, out, err = run(self.folder, 'train.py', 'excel', '--coil', 'ACP212', '--data', str(data),
                             '--reference-source', '測試用人工資料', '--run-id', 't1', '--activate')
        self.assertEqual(code, 0, err)
        summary = json.loads(out)
        self.assertTrue(summary['model_id'].startswith('acp212-excel-delta-v1-'))
        gateway = Gateway(self.folder / 'runtime')
        version = gateway.bound_folder('ACP212')
        self.assertEqual(sorted(p.name for p in version.iterdir()),
                         ['metadata.json', 'metrics.json', 'model.json', 'prediction_input.example.json', 'profile.json'])
        request = json.loads((self.folder / 'examples' / 'ACP212_request.json').read_text(encoding='utf-8'))
        result = gateway.predict(request)
        self.assertEqual(result['model_status'], 'reference_delta_correction')
        self.assertEqual(result['accuracy']['n'], 10)
        self.assertIn('測試用人工資料', result['accuracy']['statement_zh'])
        self.assertIn('不代表實測精度', result['accuracy']['statement_zh'])
        code, out, err = run(self.folder, 'train.py', 'activate', '--coil', 'ACP212', '--version', '489b48c28838')
        self.assertEqual(code, 0, err)
        self.assertEqual(Gateway(self.folder / 'runtime').predict(request)['model_status'], 'synthetic_delta_correction')

    def test_excel_problems_are_listed_and_nothing_trains(self):
        data = self.excel('bad.xlsx', [['ACP212', 31, 43, None, 88], ['ACP212', 31, 43, 17, 150]])
        code, out, err = run(self.folder, 'train.py', 'excel', '--coil', 'ACP212', '--data', str(data),
                             '--reference-source', '測試', '--run-id', 'bad')
        self.assertEqual(code, 2)
        self.assertIn('至少需要 5 筆', err)
        self.assertIn('缺少電感', err)
        self.assertIn('0～100', err)
        self.assertFalse((self.folder / 'runtime' / 'runs' / 'bad').exists())

    def test_synthetic_retrain_registers_new_version(self):
        code, out, err = run(self.folder, 'train.py', 'synthetic', '--coil', 'BCP003', '--accept-assumptions', '--run-id', 's1')
        self.assertEqual(code, 0, err)
        trained = json.loads(out)['training'][0]
        self.assertTrue(trained['model_id'].startswith('bcp003-synthetic-delta-v1-'))
        self.assertEqual(trained['accuracy']['n'], 100)

    def test_tampered_metrics_refuse_prediction(self):
        gateway = Gateway(self.folder / 'runtime')
        path = gateway.bound_folder('ACP925') / 'metrics.json'
        metrics = json.loads(path.read_text(encoding='utf-8'))
        metrics['xgboost_delta']['mae_pp'] = 0.0
        path.write_text(json.dumps(metrics), encoding='utf-8')
        request = json.loads((self.folder / 'examples' / 'ACP925_request.json').read_text(encoding='utf-8'))
        self.assertEqual(Gateway(self.folder / 'runtime').predict(request)['model_status'], 'model_integrity_error')


if __name__ == '__main__':
    unittest.main()
