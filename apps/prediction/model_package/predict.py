"""Common JSON prediction interface for the models bundled in this folder."""
import argparse
import json
import sys
from runtime.unified_models import Gateway, atomic_write, strict_read


def predict(request):
    return Gateway().predict(request)


def get_schema(coil_model=None):
    models = Gateway().list_models()
    if coil_model is None:
        if len(models) != 1:
            raise ValueError('Specify coil_model for the combined package')
        coil_model = models[0]['coil_model']
    return Gateway().describe(coil_model)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--input', help='Prediction request JSON file')
    action.add_argument('--schema', action='store_true')
    action.add_argument('--list', action='store_true')
    parser.add_argument('--coil', help='Coil model used with --schema')
    parser.add_argument('--output', help='Result JSON file; omit to print to stdout')
    args = parser.parse_args()
    if args.coil is not None and not args.schema:
        parser.error('--coil is only used with --schema; predictions read coil_model from JSON')
    if args.list:
        result = {'models': Gateway().list_models()}
    elif args.schema:
        result = get_schema(args.coil)
    else:
        result = predict(strict_read(args.input))
    if args.output:
        atomic_write(args.output, result)
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 2 if result.get('status') == 'error' else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, RuntimeError) as error:
        print(json.dumps({'status': 'error', 'message': str(error)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(2)
