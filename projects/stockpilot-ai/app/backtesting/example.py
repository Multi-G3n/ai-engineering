"""Synthetic-only Phase 7 export and backtesting verification; no database is opened."""
import argparse
import hashlib
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from .evaluation import evaluate
from .reporting import write_reports
from .validation import load_dataset

START = date(2026, 1, 1)
END = START + timedelta(days=139)
EVALUATION_START = START + timedelta(days=60)


def synthetic_export(output):
    # Reuse the Phase 7 exporter/features/report contract, without creating an engine.
    from app.data_pipeline.export import export_dataset
    from app.data_pipeline.features import engineer, FEATURE_DEFINITIONS
    from app.data_pipeline.validation import quality_report

    rows, products = [], []
    for pid, name in enumerate(('STABLE', 'TREND', 'SEASONAL', 'GAPS', 'SHORT'), 1):
        sku = 'SYNTHETIC-' + name
        products.append(dict(id=pid, sku=sku))
        for n in range(128 if pid == 5 else 0, 140):
            day = START+timedelta(days=n)
            quantity = 10 if pid == 1 else n+1 if pid == 2 else (0, 2, 4, 6, 8, 10, 12)[n % 7] if pid == 3 else 8
            status = 'unknown' if pid == 4 and n % 19 == 0 else 'incomplete' if pid == 4 and n % 23 == 0 else 'complete'
            complete = status == 'complete'
            observed = status != 'unknown'
            value = Decimal(quantity) * Decimal('1.25')
            rows.append(dict(product_id=pid, sku=sku, date=day, units_sold=quantity if complete else None,
                sales_value=value if complete else None, transaction_count=int(quantity > 0) if complete else None,
                observed_units_sold=quantity if observed else None, observed_sales_value=value if observed else None,
                observed_transaction_count=int(quantity > 0) if observed else None, coverage_status=status,
                data_source='operational' if observed else 'unknown', is_complete_day=complete))
    features = engineer(rows)
    metadata = dict(schema_version='1.0', dataset_kind='retrospective', requested_start=START,
        requested_end=END, effective_start=START, effective_end=END, as_of=END+timedelta(days=1),
        product_selection=None, feature_definitions=FEATURE_DEFINITIONS,
        row_counts=dict(daily=len(rows), features=len(features)),
        known_limitations=['SYNTHETIC ONLY. Retrospective evaluation; no production accuracy inference.'])
    return export_dataset((rows, features, quality_report(rows, features, products), metadata), output)


def verify_reports(output):
    output = Path(output)
    metadata = json.loads((output/'backtest_metadata.json').read_text(encoding='utf-8'))
    for name, expected in metadata['output_checksums'].items():
        if hashlib.sha256((output/name).read_bytes()).hexdigest() != expected:
            raise AssertionError('Synthetic report checksum mismatch.')


def run_example(output):
    root = Path(output)
    # Reserve root through the same path guards used for normal reports, before writing.
    from .reporting import reserve_directory
    root = reserve_directory(root)
    dataset_path = synthetic_export(root/'dataset')
    dataset = load_dataset(dataset_path)
    result = evaluate(dataset, EVALUATION_START, END, origin_step=7, min_comparison_samples=5)
    first = [r for r in result['daily'] if r['forecast_origin'] == EVALUATION_START and r['horizon_days'] == 1]
    stable = [r for r in first if r['product_id'] == 1]
    assert all(r['predicted_demand'] == 10 and r['absolute_error'] == 0 for r in stable)
    trend_naive = next(r for r in first if r['product_id'] == 2 and r['forecast_method'] == 'naive')
    assert trend_naive['predicted_demand'] == 60 and trend_naive['actual_demand'] == 61
    trend_ma7 = next(r for r in first if r['product_id'] == 2 and r['forecast_method'] == 'moving_average_7')
    assert trend_ma7['predicted_demand'] == 57 and trend_ma7['absolute_error'] == 4
    trend_h7 = next(r for r in result['cumulative'] if r['product_id'] == 2 and
                    r['forecast_origin'] == EVALUATION_START and r['horizon_days'] == 7 and r['forecast_method'] == 'naive')
    assert trend_h7['total_predicted_demand'] == 420 and trend_h7['total_actual_demand'] == 448
    seasonal = [r for r in result['daily'] if r['product_id'] == 3 and r['forecast_method'] == 'seasonal_naive' and r['evaluation_eligible']]
    assert seasonal and all(r['absolute_error'] == 0 for r in seasonal)
    trend_metric = next(r for r in result['product_metrics'] if r['product_id'] == 2 and r['scope'] == 'daily' and
                        r['support'] == 'method_specific' and r['horizon_days'] == 1 and r['forecast_method'] == 'naive')
    assert trend_metric['mae'] == 1 and trend_metric['mean_bias'] == -1
    assert any(r['actual_demand'] is None for r in result['daily'])
    assert any(not r['forecast_available'] for r in result['daily'] if r['product_id'] == 5)
    for comparison in result['comparison']['comparisons']:
        assert len({m['sample_count'] for m in comparison['metrics']}) == 1
    reports = write_reports(result, root/'reports')
    verify_reports(reports)
    # Compare every output byte except generation timestamps in metadata.
    with TemporaryDirectory(prefix='stockpilot-backtest-repro-') as temp:
        other = write_reports(evaluate(load_dataset(dataset_path), EVALUATION_START, END,
                                      origin_step=7, min_comparison_samples=5), Path(temp)/'reports')
        for path in reports.iterdir():
            if path.name == 'backtest_metadata.json':
                a, b = (json.loads(p.read_text(encoding='utf-8')) for p in (path, other/path.name))
                a.pop('generated_at')
                b.pop('generated_at')
                assert a == b
            else:
                assert path.read_bytes() == (other/path.name).read_bytes()
    return root, result


def main(argv=None):
    parser = argparse.ArgumentParser(description='Create and independently verify synthetic-only baseline evaluation reports; no database access.')
    parser.add_argument('--output-dir', required=True, help='New directory with an existing trusted parent')
    args = parser.parse_args(argv)
    try:
        root, result = run_example(args.output_dir)
    except (ValueError, OSError) as exc:
        parser.exit(2, f'Synthetic workflow failed: {type(exc).__name__}; check destination and permissions.\n')
    print(f'Verified SYNTHETIC retrospective reports: {root}; 5 products, 140-day span, {len(result["daily"])} daily records.')


if __name__ == '__main__':
    main()
