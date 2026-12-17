"""Chronological, origin-frozen daily and cumulative evaluation."""
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from . import LIMITATIONS, SCHEMA_VERSION
from .baselines import METHODS, OBSERVATION_REQUIREMENTS, forecast
from .metrics import DEFINITIONS, accuracy, decimal_math, errors
from .validation import spreadsheet_text, validate_targets


def parameters(start, end, horizons, methods, origin_step, origins, min_comparison_samples):
    if (type(start) is not date or type(end) is not date or start > end or
            (end-start).days >= 3660):
        raise ValueError("Evaluation requires start <= end and at most 3660 calendar days.")
    if type(origin_step) is not int or not 1 <= origin_step <= 3660:
        raise ValueError("Origin step must be between 1 and 3660 days.")
    if type(min_comparison_samples) is not int or min_comparison_samples < 1:
        raise ValueError("Minimum comparison samples must be a positive integer.")
    if not horizons or any(type(h) is not int or not 1 <= h <= 366 for h in horizons) or len(set(horizons)) != len(horizons):
        raise ValueError("Horizons must be distinct integers between 1 and 366 days.")
    if not methods or any(m not in METHODS for m in methods) or len(set(methods)) != len(methods):
        raise ValueError("Methods must be distinct supported forecast methods.")
    if end.toordinal() + max(horizons)-1 > date.max.toordinal():
        raise ValueError("Forecast dates exceed the supported calendar.")
    if origins is not None:
        if (not origins or any(type(d) is not date or not start <= d <= end for d in origins) or
                len(set(origins)) != len(origins)):
            raise ValueError("Explicit origins must be distinct dates within the evaluation range.")
        return sorted(origins)
    return [start+timedelta(days=i) for i in range(0, (end-start).days+1, origin_step)]


def _assessment(predicted, actual, forecast_reason, actual_reason):
    fp, ap = predicted is not None, actual is not None
    absolute, squared = errors(actual, predicted) if fp and ap else (None, None)
    status = 'evaluated' if fp and ap else 'forecast_unavailable' if ap else 'actual_unavailable' if fp else 'both_unavailable'
    reason = ';'.join(r for r in (forecast_reason if not fp else None, actual_reason if not ap else None) if r) or None
    return dict(absolute_error=absolute, squared_error=squared, forecast_available=fp,
                actual_available=ap, evaluation_eligible=fp and ap,
                evaluation_status=status, unavailable_reason=reason)


def _mark_common(records, methods, daily):
    support = defaultdict(set)
    for row in records:
        key = (row['product_id'], row['forecast_origin'], row['horizon_days'])
        if daily:
            key += (row['target_date'],)
        if row['evaluation_eligible']:
            support[key].add(row['forecast_method'])
    for row in records:
        key = (row['product_id'], row['forecast_origin'], row['horizon_days'])
        if daily:
            key += (row['target_date'],)
        row['common_support'] = len(support[key]) == len(methods)


def summarize(records, methods, horizons, scope, products=None):
    """Metrics use either daily records or fully verified cumulative windows, never both."""
    result = []
    groups = [(None, None)] if products is None else products
    for pid, sku in groups:
        for horizon in horizons:
            for method in methods:
                subset = [r for r in records if r['forecast_method'] == method and
                          r['horizon_days'] == horizon and (pid is None or r['product_id'] == pid)]
                for support in ('method_specific', 'common_support'):
                    eligible = [r for r in subset if r['evaluation_eligible'] and
                                (support == 'method_specific' or r['common_support'])]
                    actual_field = 'actual_demand' if scope == 'daily' else 'total_actual_demand'
                    predicted_field = 'predicted_demand' if scope == 'daily' else 'total_predicted_demand'
                    result.append(dict(
                        **({} if pid is None else dict(product_id=pid, sku=sku)),
                        scope=scope, support=support, horizon_days=horizon, forecast_method=method,
                        total_records=len(subset), forecast_available_count=sum(r['forecast_available'] for r in subset),
                        actual_available_count=sum(r['actual_available'] for r in subset),
                        eligible_count=len(eligible), skipped_count=len(subset)-len(eligible),
                        forecast_availability_percentage=Decimal(100)*sum(r['forecast_available'] for r in subset)/len(subset) if subset else None,
                        **accuracy((r[actual_field], r[predicted_field]) for r in eligible)))
    return result


@decimal_math
def evaluate(dataset, start, end, horizons=(1, 7, 30), methods=METHODS, origin_step=1,
             sku=None, origins=None, min_comparison_samples=30):
    horizons, methods = tuple(horizons), tuple(methods)
    origin_dates = parameters(start, end, horizons, methods, origin_step, origins, min_comparison_samples)
    horizons = sorted(horizons)
    methods = [m for m in METHODS if m in methods]
    validate_targets(dataset.rows)
    if dataset.metadata.get('dataset_kind') != 'retrospective' or dataset.metadata.get('schema_version') != '1.0':
        raise ValueError("Evaluation requires a validated retrospective schema-1.0 dataset.")
    selected = [r for r in dataset.rows if sku is None or r['sku'] == spreadsheet_text(sku)]
    if sku is not None and not selected:
        raise ValueError("Selected SKU is absent from the dataset.")
    by_product = defaultdict(dict)
    product_skus = {}
    for row in selected:
        by_product[row['product_id']][row['date']] = row
        product_skus[row['product_id']] = row['sku']
    daily, cumulative = [], []
    for pid, product_rows in sorted(by_product.items()):
        history = {day: row['units_sold'] for day, row in product_rows.items()}
        for origin in origin_dates:
            for horizon in horizons:
                dates = [origin+timedelta(days=i) for i in range(horizon)]
                actuals = [history.get(day) if day <= end else None for day in dates]
                actual_count = sum(a is not None for a in actuals)
                for method in methods:
                    predictions, reason = forecast(history, origin, horizon, method)
                    base = dict(product_id=pid, sku=product_skus[pid], forecast_origin=origin,
                                horizon_days=horizon, forecast_method=method)
                    for lead, (target, actual) in enumerate(zip(dates, actuals)):
                        prediction = predictions[lead] if predictions is not None else None
                        actual_reason = 'outside_evaluation_range' if target > end else 'missing_verified_actual'
                        daily.append(dict(base, target_date=target, predicted_demand=prediction, actual_demand=actual,
                                          **_assessment(prediction, actual, reason, actual_reason)))
                    predicted_total = sum(predictions, Decimal(0)) if predictions is not None else None
                    actual_total = sum(actuals) if actual_count == horizon else None
                    cumulative.append(dict(base, total_predicted_demand=predicted_total, total_actual_demand=actual_total,
                        actual_complete_days=actual_count, evaluation_coverage=Decimal(actual_count)/horizon,
                        **_assessment(predicted_total, actual_total, reason,
                                      'window_exceeds_evaluation_end' if dates[-1] > end else 'incomplete_actual_window')))
    _mark_common(daily, methods, True)
    _mark_common(cumulative, methods, False)
    # Canonical loop order: product, origin, horizon, method, target date.
    metrics = summarize(daily, methods, horizons, 'daily') + summarize(cumulative, methods, horizons, 'cumulative')
    products = sorted(product_skus.items())
    product_metrics = summarize(daily, methods, horizons, 'daily', products) + summarize(cumulative, methods, horizons, 'cumulative', products)
    comparisons = []
    for scope in ('daily', 'cumulative'):
        for horizon in horizons:
            shared = [r for r in metrics if r['support'] == 'common_support' and r['scope'] == scope and r['horizon_days'] == horizon]
            count = shared[0]['sample_count'] if shared else 0
            enough = count >= min_comparison_samples
            lowest = min((r['mae'] for r in shared), default=None) if enough else None
            comparisons.append(dict(scope=scope, horizon_days=horizon, common_sample_count_per_method=count,
                minimum_samples=min_comparison_samples, sufficient_common_support=enough,
                lowest_mae_methods=[r['forecast_method'] for r in shared if r['mae'] == lowest] if enough else [],
                status='descriptive_comparison_only' if enough else 'insufficient_common_support',
                metrics=shared))
    comparison = dict(dataset_classification='retrospective', methods=methods, comparisons=comparisons,
                      ranking_policy='Lowest MAE is descriptive only on common support; no significance or production-best claim.',
                      method_specific_samples_may_differ=True)
    metadata = dict(backtesting_schema_version=SCHEMA_VERSION, dataset_schema_version=dataset.metadata['schema_version'],
        dataset_checksum=dataset.metadata.get('dataset_checksum'), dataset_classification='retrospective',
        forecast_methods=methods, forecast_horizons=horizons, evaluation_start=start, evaluation_end=end,
        forecast_origin_step=origin_step, explicit_origins=sorted(origins) if origins is not None else None,
        forecast_origin_count=len(origin_dates), product_selection=sku, total_products=len(products),
        observation_requirements={m: OBSERVATION_REQUIREMENTS[m] for m in methods}, metric_definitions=DEFINITIONS,
        min_comparison_samples=min_comparison_samples, decimal_precision=28,
        window_policy='Origins inclusive; targets after evaluation end unavailable; daily partial windows eligible individually; cumulative requires all actuals.',
        evaluation_sample_counts=dict(daily=len(daily), cumulative=len(cumulative),
            daily_eligible=sum(r['evaluation_eligible'] for r in daily),
            cumulative_eligible=sum(r['evaluation_eligible'] for r in cumulative)),
        common_support_counts=[{k: r[k] for k in ('scope', 'horizon_days', 'common_sample_count_per_method')} for r in comparisons],
        unavailable_reason_counts=dict(sorted(Counter(r['unavailable_reason'] for r in cumulative if r['unavailable_reason']).items())),
        forecast_availability=[{k: r[k] for k in ('scope', 'horizon_days', 'forecast_method', 'forecast_available_count', 'total_records')} for r in metrics if r['support']=='method_specific'],
        known_limitations=LIMITATIONS)
    return dict(daily=daily, cumulative=cumulative, metrics=metrics, product_metrics=product_metrics,
                comparison=comparison, metadata=metadata)
