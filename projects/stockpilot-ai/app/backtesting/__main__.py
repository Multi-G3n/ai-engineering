"""Offline evaluation of Phase 7 exports. No application database imports."""
import argparse

from .baselines import METHODS
from .evaluation import evaluate
from .reporting import write_reports
from .validation import calendar, load_dataset


def main(argv=None):
    parser = argparse.ArgumentParser(description='Retrospective walk-forward statistical baseline evaluation; no database or APIs required.')
    parser.add_argument('--input-dir', required=True)
    parser.add_argument('--output-dir', required=True)
    parser.add_argument('--start-date', required=True, type=calendar)
    parser.add_argument('--end-date', required=True, type=calendar)
    parser.add_argument('--horizons', type=int, nargs='+', default=[1, 7, 30])
    parser.add_argument('--origin-step', type=int, default=1)
    parser.add_argument('--origins', type=calendar, nargs='+', help='Explicit origins, overriding the regular origin schedule')
    parser.add_argument('--sku')
    parser.add_argument('--methods', choices=METHODS, nargs='+', default=list(METHODS))
    parser.add_argument('--min-comparison-samples', type=int, default=30)
    args = parser.parse_args(argv)
    try:
        dataset = load_dataset(args.input_dir)
        result = evaluate(dataset, args.start_date, args.end_date, horizons=args.horizons,
                          origin_step=args.origin_step, origins=args.origins, sku=args.sku,
                          methods=args.methods, min_comparison_samples=args.min_comparison_samples)
        path = write_reports(result, args.output_dir)
    except ValueError as exc:
        parser.exit(2, f'Backtest failed: {exc}\n')
    except FileExistsError:
        parser.exit(2, 'Backtest failed: output directory already exists; choose a new destination.\n')
    except OSError:
        parser.exit(2, 'Backtest failed: cannot read input or create reports; check paths and permissions.\n')
    print(f'Retrospective backtest exported to {path}; {len(result["daily"])} daily forecast records.')


if __name__ == '__main__':
    main()
