"""Deterministic, spreadsheet-safe reports, exclusively into a new local directory."""
import csv
import hashlib
import io
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from .validation import spreadsheet_text

BASE = ('product_id', 'sku', 'forecast_origin', 'horizon_days', 'forecast_method')
ASSESSMENT = ('absolute_error', 'squared_error', 'forecast_available', 'actual_available',
              'evaluation_eligible', 'evaluation_status', 'unavailable_reason', 'common_support')
DAILY = (*BASE, 'target_date', 'predicted_demand', 'actual_demand', *ASSESSMENT)
CUMULATIVE = (*BASE, 'total_predicted_demand', 'total_actual_demand', 'actual_complete_days',
              'evaluation_coverage', *ASSESSMENT)
METRICS = ('scope', 'support', 'horizon_days', 'forecast_method', 'total_records',
           'forecast_available_count', 'actual_available_count', 'eligible_count', 'skipped_count',
           'forecast_availability_percentage', 'sample_count', 'mae', 'rmse', 'wape',
           'mean_bias', 'percentage_bias')


def serialize(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Reports cannot contain non-finite values.")
        return format(value, 'f')
    raise TypeError('Unsupported report value.')


def json_bytes(value):
    return (json.dumps(value, default=serialize, allow_nan=False, sort_keys=True, indent=2)+'\n').encode('utf-8')


def csv_bytes(rows, fields):
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator='\n')
    writer.writeheader()
    for row in rows:
        writer.writerow({key: spreadsheet_text(value) if isinstance(value, str) else
                         serialize(value) if isinstance(value, (date, Decimal)) else value
                         for key, value in row.items()})
    return buffer.getvalue().encode('utf-8')


def write_reports(result, output):
    files = {
        'forecast_predictions.csv': csv_bytes(result['daily'], DAILY),
        'horizon_predictions.csv': csv_bytes(result['cumulative'], CUMULATIVE),
        'forecast_metrics.csv': csv_bytes(result['metrics'], METRICS),
        'product_metrics.csv': csv_bytes(result['product_metrics'], ('product_id', 'sku', *METRICS)),
        'model_comparison.json': json_bytes(result['comparison']),
    }
    metadata = dict(result['metadata'], generated_at=datetime.now(timezone.utc).isoformat(),
                    output_checksums={name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
                    checksum_policy='SHA-256 of each output except this metadata file (no self checksum)',
                    value_encoding='UTF-8 CSV; null empty; formula-like text apostrophe-prefixed; Decimal JSON values are strings without quantization')
    files['backtest_metadata.json'] = json_bytes(metadata)
    target = reserve_directory(output)
    for name, contents in files.items():
        with (target/name).open('xb') as stream:
            stream.write(contents)
    return target


def reserve_directory(output):
    target = Path(output).absolute()
    if '..' in target.parts:
        raise ValueError('Output path must not contain parent traversal.')
    if any(p.is_symlink() or (hasattr(p, 'is_junction') and p.is_junction()) for p in (target, *target.parents)):
        raise ValueError('Output path must not traverse symlinks or junctions.')
    target.mkdir(exist_ok=False)
    return target
