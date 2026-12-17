"""Phase 8 integrity checks plus Phase 7 feature semantics, independently recomputed."""
import hashlib
import json
import math
from pathlib import Path
from decimal import Decimal

from app.backtesting.validation import Dataset, FEATURE_FIELDS, _csv, load_dataset as load_phase7
from .features import FEATURES, PHASE7_DEFINITIONS, feature_row


def load_dataset(directory):
    dataset = load_phase7(directory)
    root = Path(directory)
    metadata = json.loads((root/'dataset_metadata.json').read_text(encoding='utf-8'))
    if metadata.get('feature_definitions') != PHASE7_DEFINITIONS:
        raise ValueError('Phase 7 feature definitions are missing or incompatible with ML feature schema 1.0.')
    daily = (root/'daily_demand.csv').read_bytes()
    feature_bytes = (root/'demand_features.csv').read_bytes()
    if hashlib.sha256(daily+feature_bytes).hexdigest() != dataset.metadata['dataset_checksum']:
        raise ValueError('Dataset changed during ML loading.')
    raw = _csv(feature_bytes, FEATURE_FIELDS)
    histories = {}
    for row in dataset.rows:
        histories.setdefault(row['product_id'], {})[row['date']] = row['units_sold']
    for row, exported in zip(dataset.rows, raw):
        history, origin = histories[row['product_id']], row['date']
        expected = feature_row(history, origin)
        for name in FEATURES:
            value = exported[name]
            actual = int(value == 'True') if name == 'is_weekend' else None if value == '' else float(Decimal(value))
            if actual is not None and (not math.isfinite(actual) or actual < 0):
                raise ValueError('ML feature values must be finite and nonnegative.')
            if name in ('day_of_week', 'day_of_month', 'month', 'is_weekend'):
                compare = True
            elif name.startswith('lag_'):
                compare = origin.toordinal()-int(name.rsplit('_',1)[1]) >= min(history).toordinal()
            else:
                window = int(name.rsplit('_',1)[1])
                compare = origin.toordinal()-window >= min(history).toordinal()
                if name.startswith('completed_days_') and (actual is None or actual != int(actual) or not 0 <= actual <= window):
                    raise ValueError('Invalid preceding completed-day count.')
            if name.startswith('lag_') and actual is not None and actual != int(actual):
                raise ValueError('Historical demand lags must be integer observations.')
            if compare:
                reference = expected[name]
                if ((actual is None) != (reference is None) or
                        (actual is not None and not math.isclose(actual, reference, rel_tol=1e-12, abs_tol=1e-12))):
                    raise ValueError(f'Exported feature {name} contradicts preceding verified demand/calendar semantics.')
    return Dataset(dataset.rows, dict(dataset.metadata, ml_features_validated=True,
                                     feature_definitions=PHASE7_DEFINITIONS))


def product_histories(dataset, sku=None):
    from app.backtesting.validation import spreadsheet_text, validate_targets
    validate_targets(dataset.rows)
    if not dataset.metadata.get('ml_features_validated'):
        raise ValueError('ML requires feature-validated Phase 7 exports.')
    histories, products = {}, {}
    for row in dataset.rows:
        if sku is None or row['sku'] == spreadsheet_text(sku):
            pid = row['product_id']
            histories.setdefault(pid, {})[row['date']] = row['units_sold']
            products[pid] = row['sku']
    if sku is not None and not products:
        raise ValueError('Selected SKU is absent from the validated dataset.')
    return histories, products
