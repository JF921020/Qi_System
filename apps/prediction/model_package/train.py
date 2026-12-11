"""Automated training for every coil model in this folder.

Two ways to train, one model format. Every version lands in runtime/model_store/<coil>/<version>/
with its own metrics.json (leave-one-out MAE); predict.py reports that MAE with each result.

  python train.py list
  python train.py synthetic --coil ACP212 --accept-assumptions      # or --coil all
  python train.py excel --coil ACP212 --data history.xlsx --reference-source "實測" [--measured] [--activate]
  python train.py register --folder runtime/runs/<run-id>/<coil>
  python train.py versions --coil ACP212
  python train.py activate --coil ACP212 --version 489b48c28838
"""
import argparse
import contextlib
from datetime import datetime
import json
import sys

from runtime import coil_models as core
from runtime import excel_training
from runtime.unified_models import Gateway, atomic_write

try:
    import matplotlib  # optional: only used for the run's report.html charts
    HAS_PLOTS = True
except ImportError:
    HAS_PLOTS = False

RUN_ID_CHARS = set('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_')


def run_id(value):
    if not value or set(value) - RUN_ID_CHARS:
        raise argparse.ArgumentTypeError('run-id 只能用英數字、- 和 _')
    return value


def coils(gateway, value):
    names = core.read(gateway.root / 'registry.json')['coil_models']
    if value == 'all':
        return names
    if value not in names:
        raise ValueError('未知型號：' + value)
    return [value]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='action', required=True)
    sub.add_parser('list', help='各型號目前使用的版本與 MAE')
    s = sub.add_parser('synthetic', help='依規格產生 100 筆合成資料重訓，完成後自動啟用')
    s.add_argument('--coil', required=True, help='型號，或 all')
    s.add_argument('--run-id', type=run_id, default=datetime.now().strftime('%Y%m%d-%H%M%S'))
    s.add_argument('--accept-assumptions', action='store_true', help='確認已檢查 runtime/profiles 的假設')
    s = sub.add_parser('excel', help='用歷史 Excel / CSV 的效率欄訓練')
    s.add_argument('--coil', required=True)
    s.add_argument('--data', required=True, help='.xlsx 或 .csv')
    s.add_argument('--reference-source', required=True, help='效率欄的來源，會寫進精度聲明，例如：實測、廠商模擬、平台預測值')
    s.add_argument('--measured', action='store_true', help='效率欄確定是實測值時才加')
    s.add_argument('--no-fill', action='store_true', help='缺欄位時直接報錯，不用規格名目值補入')
    s.add_argument('--activate', action='store_true', help='訓練完成後立即啟用此版本')
    s.add_argument('--run-id', type=run_id, default=datetime.now().strftime('%Y%m%d-%H%M%S'))
    s = sub.add_parser('register', help='啟用一個已完成的訓練紀錄資料夾')
    s.add_argument('--folder', required=True)
    s = sub.add_parser('versions', help='列出某型號所有已儲存版本與 MAE')
    s.add_argument('--coil', required=True)
    s = sub.add_parser('activate', help='切換到已儲存的版本（可用來還原）')
    s.add_argument('--coil', required=True)
    s.add_argument('--version', required=True, help='model_store/<型號>/ 底下的資料夾名稱')
    parser.add_argument('--output', help='結果另存成 JSON 檔')
    args = parser.parse_args()
    gateway = Gateway()

    if args.action == 'list':
        result = {'models': []}
        for row in gateway.list_models():
            acc = gateway.accuracy(row['coil_model']) if row['model_status'] == 'ready' else None
            result['models'].append(dict(row, data_kind=acc and acc['data_kind'],
                                         ai_mae_pp=acc and acc['ai_corrected']['mae_pp'],
                                         formula_mae_pp=acc and acc['formula_only']['mae_pp']))
    elif args.action == 'synthetic':
        if not args.accept_assumptions:
            parser.error('請先檢查 runtime/profiles 的假設，再加上 --accept-assumptions')
        targets = coils(gateway, args.coil)
        result = {'training': []}
        for coil in targets:
            folder = core.generate(coil, gateway.root / 'runs' / args.run_id)
            with contextlib.redirect_stdout(sys.stderr):  # progress lines go to stderr; stdout stays JSON
                trained = core.train(folder, plots=HAS_PLOTS)
            result['training'].append({'coil_model': coil, 'run_folder': str(folder),
                                       'model_id': trained.get('registered_model_id'),
                                       'accuracy': gateway.accuracy(coil)})
    elif args.action == 'excel':
        result = excel_training.train(args.coil, args.data, reference_source=args.reference_source,
                                      measured=args.measured, fill=not args.no_fill, run_id=args.run_id,
                                      activate=args.activate)
        if not result['activated']:
            result['next_step'] = f'確認 MAE 後，執行 python train.py register --folder "{result["run_folder"]}" 啟用'
    elif args.action == 'register':
        model_id = gateway.register_run(args.folder)
        coil = model_id.split('-')[0].upper()
        result = {'model_id': model_id, 'accuracy': gateway.accuracy(coil)}
    elif args.action == 'versions':
        result = {'coil_model': args.coil, 'versions': gateway.versions(args.coil)}
    else:
        result = {'model_id': gateway.activate(args.coil, args.version), 'accuracy': gateway.accuracy(args.coil)}
    if args.output:
        atomic_write(args.output, result)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, RuntimeError, FileExistsError) as error:
        print('錯誤：' + str(error), file=sys.stderr)
        sys.exit(2)
