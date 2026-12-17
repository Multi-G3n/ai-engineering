"""Validate schema-1.0 Phase 7 files without importing the database application."""
import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

DAILY_FIELDS = ('product_id', 'sku', 'date', 'units_sold', 'sales_value', 'transaction_count',
                'observed_units_sold', 'observed_sales_value', 'observed_transaction_count',
                'coverage_status', 'data_source', 'is_complete_day')
FEATURE_FIELDS = (*DAILY_FIELDS, 'day_of_week', 'day_of_month', 'month', 'is_weekend',
                  *(f'lag_{n}' for n in (1, 7, 14, 28)),
                  *(name for n in (7, 14, 28) for name in
                    (f'completed_days_{n}', f'rolling_mean_{n}', f'rolling_std_{n}')))


@dataclass(frozen=True)
class Dataset:
    rows: tuple
    metadata: dict


def calendar(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError("Dates must use YYYY-MM-DD.")
    return date.fromisoformat(value)


def spreadsheet_text(value):
    """Match Phase 7's SKU encoding; preserve encoded identities in reports."""
    return "'" + value if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else value


def _csv(data, expected):
    try:
        reader = csv.DictReader(io.StringIO(data.decode('utf-8'), newline=''), strict=True)
        if reader.fieldnames != list(expected):
            raise ValueError("Dataset CSV columns do not match schema 1.0.")
        result = list(reader)
        if any(None in row or any(value is None for value in row.values()) for row in result):
            raise ValueError("Dataset CSV has invalid row widths.")
        return result
    except (UnicodeError, csv.Error):
        raise ValueError("Dataset CSV is not valid UTF-8 CSV.") from None


def _integer(value):
    if not re.fullmatch(r'0|[1-9][0-9]*', value):
        raise ValueError("Demand and counts must be nonnegative integers.")
    return int(value)


def _money(value):
    if not re.fullmatch(r'[0-9]+\.[0-9]{2}', value):
        raise ValueError("Monetary fields must be nonnegative decimal amounts with two places.")
    return Decimal(value)


def validate_targets(rows):
    """Validate the minimal typed targets used by the evaluator, including ordering/gaps."""
    previous, skus, sku_ids = None, {}, {}
    for row in rows:
        pid, sku, day, target = (row[k] for k in ('product_id', 'sku', 'date', 'units_sold'))
        if type(pid) is not int or pid < 1 or not isinstance(sku, str) or not sku or type(day) is not date:
            raise ValueError("Invalid product identifier or date.")
        key = (pid, day)
        if previous is not None:
            if key <= previous:
                raise ValueError("Duplicate or non-chronological product/date rows.")
            if pid == previous[0] and (day-previous[1]).days != 1:
                raise ValueError("Missing calendar dates within a product observation period.")
        previous = key
        if (pid in skus and skus[pid] != sku) or (sku in sku_ids and sku_ids[sku] != pid):
            raise ValueError("Inconsistent product/SKU mapping.")
        skus[pid], sku_ids[sku] = sku, pid
        status, complete = row['coverage_status'], row['is_complete_day']
        if type(complete) is not bool or status not in ('complete', 'incomplete', 'unknown'):
            raise ValueError("Invalid coverage status.")
        if complete != (status == 'complete'):
            raise ValueError("Coverage flag/status mismatch.")
        if complete:
            if type(target) is not int or target < 0:
                raise ValueError("Complete days require verified nonnegative integer targets.")
        elif target is not None:
            raise ValueError("Incomplete/unknown demand targets must be null.")


def load_dataset(directory):
    """Check both CSV digests and their combined digest, then validate canonical daily data.

    Checksums detect accidental corruption; metadata is not a signature or authenticity proof.
    Only fixed Phase 7 filenames are read. Feature values never enter forecasting inputs.
    """
    root = Path(directory)
    try:
        metadata = json.loads((root/'dataset_metadata.json').read_text(encoding='utf-8'))
        daily = (root/'daily_demand.csv').read_bytes()
        features = (root/'demand_features.csv').read_bytes()
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Cannot read a complete Phase 7 dataset export.") from None
    if not isinstance(metadata, dict) or metadata.get('schema_version') != '1.0':
        raise ValueError("Unsupported dataset schema version; expected 1.0.")
    if metadata.get('dataset_kind') != 'retrospective':
        raise ValueError("Dataset must explicitly be classified as retrospective.")
    checksums = metadata.get('file_checksums')
    if not isinstance(checksums, dict):
        raise ValueError("Dataset file checksums are missing.")
    for name, contents in (('daily_demand.csv', daily), ('demand_features.csv', features)):
        if checksums.get(name) != hashlib.sha256(contents).hexdigest():
            raise ValueError(f"Dataset checksum mismatch: {name}.")
    if metadata.get('dataset_checksum') != hashlib.sha256(daily+features).hexdigest():
        raise ValueError("Combined dataset checksum mismatch.")
    raw = _csv(daily, DAILY_FIELDS)
    feature_rows = _csv(features, FEATURE_FIELDS)
    counts = metadata.get('row_counts')
    if (not isinstance(counts, dict) or type(counts.get('daily')) is not int or
            type(counts.get('features')) is not int or counts['daily'] != len(raw) or
            counts['features'] != len(feature_rows) or len(raw) != len(feature_rows)):
        raise ValueError("Dataset row counts do not match metadata.")
    rows = []
    for row, feature in zip(raw, feature_rows):
        if any(row[key] != feature[key] for key in DAILY_FIELDS):
            raise ValueError("Feature and daily CSV target rows disagree.")
        if row['is_complete_day'] not in ('True', 'False'):
            raise ValueError("Invalid complete-day flag.")
        for name in FEATURE_FIELDS[len(DAILY_FIELDS):]:
            value = feature[name]
            if name == 'is_weekend':
                if value not in ('True', 'False'):
                    raise ValueError("Invalid feature boolean.")
            elif value:
                try:
                    if not Decimal(value).is_finite():
                        raise ValueError("Non-finite feature value.")
                except InvalidOperation:
                    raise ValueError("Invalid feature value.") from None
        typed = dict(product_id=_integer(row['product_id']), sku=row['sku'], date=calendar(row['date']),
                     units_sold=None if row['units_sold'] == '' else _integer(row['units_sold']),
                     coverage_status=row['coverage_status'], is_complete_day=row['is_complete_day'] == 'True')
        source = row['data_source']
        if source not in ('operational', 'historical', 'unknown'):
            raise ValueError("Invalid data source.")
        values = {name: None if row[name] == '' else
                  _money(row[name]) if 'value' in name else _integer(row[name])
                  for name in ('sales_value', 'transaction_count', 'observed_units_sold',
                               'observed_sales_value', 'observed_transaction_count')}
        status = typed['coverage_status']
        if status == 'complete':
            if (source == 'unknown' or any(v is None for v in values.values()) or
                    values['observed_units_sold'] != typed['units_sold'] or
                    values['sales_value'] != values['observed_sales_value'] or
                    values['transaction_count'] != values['observed_transaction_count']):
                raise ValueError("Complete-day diagnostics/targets are inconsistent.")
            if ((typed['units_sold'] == 0) != (values['transaction_count'] == 0) or
                    (typed['units_sold'] == 0 and values['sales_value'] != 0)):
                raise ValueError("Zero-demand counts/value are inconsistent.")
        else:
            if values['sales_value'] is not None or values['transaction_count'] is not None:
                raise ValueError("Unverified targets must remain null.")
            observed = [values[n] for n in ('observed_units_sold', 'observed_sales_value', 'observed_transaction_count')]
            if status == 'unknown' and (source != 'unknown' or any(v is not None for v in observed)):
                raise ValueError("Unknown days must have null diagnostics and unknown source.")
            if status == 'incomplete' and (source == 'unknown' or any(v is None for v in observed) or
                                            observed[0] <= 0 or observed[2] <= 0):
                raise ValueError("Incomplete days require observed diagnostics, never targets.")
        rows.append(typed)
    validate_targets(rows)
    try:
        start, end, as_of = (calendar(metadata[k]) for k in ('requested_start', 'requested_end', 'as_of'))
        if start > end or start >= as_of:
            raise ValueError("Invalid dataset range metadata.")
        if any(not start <= r['date'] <= end or r['date'] >= as_of for r in rows):
            raise ValueError("Dataset dates contradict requested range or as-of metadata.")
        dates = [r['date'] for r in rows]
        expected = [min(dates).isoformat(), max(dates).isoformat()] if dates else [None, None]
        if [metadata.get('effective_start'), metadata.get('effective_end')] != expected:
            raise ValueError("Dataset effective range metadata mismatch.")
        selection = metadata['product_selection']
        if selection is not None and (not isinstance(selection, str) or
                                      any(r['sku'] != spreadsheet_text(selection) for r in rows)):
            raise ValueError("Dataset product selection metadata mismatch.")
    except (KeyError, TypeError):
        raise ValueError("Required dataset metadata is missing or invalid.") from None
    # Whitelist metadata: never propagate arbitrary JSON keys into reports.
    safe = {k: metadata[k] for k in ('schema_version', 'dataset_kind', 'dataset_checksum',
                                    'effective_start', 'effective_end', 'as_of')}
    return Dataset(tuple(rows), safe)
