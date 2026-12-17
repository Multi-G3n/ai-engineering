"""Origin-frozen ML paths and Phase 8 statistical scoring on identical observations."""
from datetime import timedelta
from decimal import Decimal

from app.backtesting.baselines import METHODS, forecast
from app.backtesting.evaluation import _assessment, _mark_common, summarize
from app.backtesting.metrics import accuracy, decimal_math
from .features import feature_row, vector
from .models import predict_model


@decimal_math
def stage_records(history, pid, sku, origins, end, horizons, fitted, unavailable=None):
    daily, cumulative = [], []
    unavailable = unavailable or {}
    for origin in origins:
        features = vector(feature_row(history, origin))
        ml_paths = {}
        for name, model in fitted.items():
            if model is None or features is None:
                ml_paths[name] = (None, 0, unavailable.get(name, 'missing_origin_features' if features is None else 'model_unavailable'))
            else:
                try:
                    values, clipped = predict_model(model, features, max(horizons))
                    ml_paths[name] = (values, clipped, None)
                except ValueError:
                    ml_paths[name] = (None, 0, 'invalid_model_prediction')
        for horizon in sorted(horizons):
            actuals = [history.get(origin+timedelta(days=i)) if origin+timedelta(days=i) <= end else None for i in range(horizon)]
            count = sum(a is not None for a in actuals)
            for method in (*METHODS, *fitted):
                if method in METHODS:
                    predictions, reason = forecast(history, origin, horizon, method)
                    clipped = 0
                else:
                    full, clipped, reason = ml_paths[method]
                    predictions = full[:horizon] if full is not None else None
                base = dict(product_id=pid, sku=sku, forecast_origin=origin, horizon_days=horizon, forecast_method=method)
                for i, actual in enumerate(actuals):
                    prediction = Decimal(str(predictions[i])) if predictions is not None else None
                    target = origin+timedelta(days=i)
                    daily.append(dict(base, target_date=target, predicted_demand=prediction, actual_demand=actual,
                        **_assessment(prediction, actual, reason, 'outside_stage_range' if target > end else 'missing_verified_actual')))
                predicted = sum((Decimal(str(v)) for v in predictions), Decimal(0)) if predictions is not None else None
                actual = sum(actuals) if count == horizon else None
                cumulative.append(dict(base, total_predicted_demand=predicted, total_actual_demand=actual,
                    actual_complete_days=count, evaluation_coverage=Decimal(count)/horizon, clipped_predictions=clipped,
                    **_assessment(predicted, actual, reason, 'window_exceeds_stage_end' if origin+timedelta(days=horizon-1)>end else 'incomplete_actual_window')))
    return daily, cumulative


def metrics(daily, cumulative, methods, horizons, products):
    _mark_common(daily, methods, True)
    _mark_common(cumulative, methods, False)
    return (summarize(daily, methods, horizons, 'daily') + summarize(cumulative, methods, horizons, 'cumulative'),
            summarize(daily, methods, horizons, 'daily', sorted(products.items())) +
            summarize(cumulative, methods, horizons, 'cumulative', sorted(products.items())))


@decimal_math
def paired(records, pid, model, baseline, horizon):
    lookup = {(r['forecast_origin'],r['forecast_method']):r for r in records if
              r['product_id']==pid and r['horizon_days']==horizon and r['evaluation_eligible']}
    origins = sorted({origin for origin, method in lookup if method==model and (origin,baseline) in lookup})
    ml = accuracy((lookup[(o,model)]['total_actual_demand'],lookup[(o,model)]['total_predicted_demand']) for o in origins)
    statistical = accuracy((lookup[(o,baseline)]['total_actual_demand'],lookup[(o,baseline)]['total_predicted_demand']) for o in origins)
    improvement = (100*(statistical['mae']-ml['mae'])/statistical['mae']) if statistical['mae'] not in (None,0) else None
    subset = [r for r in records if r['product_id']==pid and r['horizon_days']==horizon and r['forecast_method']==model]
    availability = Decimal(sum(r['forecast_available'] for r in subset))/len(subset) if subset else Decimal(0)
    return dict(sample_count=len(origins), ml_metrics=ml, baseline_metrics=statistical,
                relative_mae_improvement_percent=improvement, forecast_availability=availability)


def select_baseline(records, pid, horizon):
    subset = [r for r in records if r['product_id']==pid and r['horizon_days']==horizon and r['forecast_method'] in METHODS]
    by_origin = {}
    for row in subset:
        if row['evaluation_eligible']:
            by_origin.setdefault(row['forecast_origin'], {})[row['forecast_method']] = row
    common = [values for _,values in sorted(by_origin.items()) if len(values)==len(METHODS)]
    scores = {method:accuracy((v[method]['total_actual_demand'],v[method]['total_predicted_demand']) for v in common) for method in METHODS}
    best = min(METHODS, key=lambda m:scores[m]['mae']) if common else None
    return dict(method=best, common_sample_count=len(common), scores=scores,
                selection_rule='Lowest validation cumulative MAE on all-six-baseline common support; canonical order breaks ties.')


def acceptance(comparison, config, min_origins, ready=True):
    reasons = []
    if not ready:
        reasons.append('insufficient_training_readiness')
    if comparison['sample_count'] < max(config.min_common_samples,min_origins):
        reasons.append('insufficient_pairwise_common_support')
    if comparison['forecast_availability'] < Decimal(str(config.min_availability)):
        reasons.append('insufficient_forecast_availability')
    improvement = comparison['relative_mae_improvement_percent']
    if improvement is None:
        reasons.append('undefined_relative_improvement')
    elif improvement < Decimal(str(config.min_improvement_percent)):
        reasons.append('improvement_below_frozen_threshold')
    return dict(accepted=not reasons, reasons=reasons)
