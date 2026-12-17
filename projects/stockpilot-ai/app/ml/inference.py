"""Standalone experimental inference with explicit StockPilot fallback provenance."""
from datetime import date, timedelta
from decimal import Decimal

from app.backtesting.baselines import forecast
from app.backtesting.metrics import decimal_math
from .dataset import product_histories
from .features import feature_row, vector
from .models import OptionalDependencyError, predict_model


@decimal_math
def predict(dataset, product_id, origin, horizon, registry=None, run_id=None, model_id=None):
    if type(origin) is not date or type(horizon) is not int or horizon not in (1,7,30):
        raise ValueError('Prediction requires a calendar origin and horizon 1, 7, or 30.')
    if origin.toordinal()+horizon-1>date.max.toordinal():
        raise ValueError('Prediction dates exceed the supported calendar.')
    histories,products = product_histories(dataset)
    if product_id not in histories:
        raise ValueError('Unknown product identifier.')
    history = histories[product_id]
    features = vector(feature_row(history,origin))
    values,clipped,reason,version = None,0,None,None
    if registry is None or not run_id or not model_id:
        reason = 'ml_model_not_selected'
    elif features is None:
        reason = 'missing_origin_features'
    else:
        try:
            # Inspect eligibility before executing any trusted pickle payload.
            manifest = registry.inspect(run_id)
            entry = manifest['models'].get(model_id)
            if entry is None:
                reason = 'model_not_in_registry'
            elif entry['product_id']!=product_id or entry['sku']!=products[product_id]:
                reason = 'model_product_or_current_sku_mismatch'
            elif origin<=date.fromisoformat(entry['information_cutoff']):
                reason = 'model_information_not_available_at_origin'
            elif horizon not in entry['supported_horizons']:
                reason = 'unsupported_model_horizon'
            elif horizon not in entry['accepted_horizons']:
                reason = 'model_not_accepted_for_horizon'
            else:
                model,entry,manifest = registry.load(run_id,model_id)
                values,clipped = predict_model(model,features,horizon)
                version = run_id+'/'+model_id
        except OptionalDependencyError:
            reason = 'optional_ml_dependencies_unavailable'
        except (ValueError,KeyError,TypeError):
            reason = 'untrusted_corrupted_or_incompatible_model'
    method = 'ml' if values is not None else 'stockpilot'
    if values is None:
        values,fallback_unavailable = forecast(history,origin,horizon,'stockpilot')
        if values is None:
            reason = (reason or 'ml_unavailable')+';'+fallback_unavailable
            method = 'unavailable'
    predictions = [Decimal(str(v)) for v in values] if values is not None else None
    return dict(product_id=product_id,sku=products[product_id],forecast_origin=origin,horizon_days=horizon,
        target_dates=[origin+timedelta(days=i) for i in range(horizon)],daily_predicted_demand=predictions,
        cumulative_predicted_demand=sum(predictions,Decimal(0)) if predictions is not None else None,
        forecast_method=method,model_version=version,prediction_status='ml_available' if method=='ml' else
        'statistical_fallback' if values is not None else 'unavailable',fallback_reason=reason,
        clipped_predictions=clipped,classification='retrospective',dataset_checksum=dataset.metadata['dataset_checksum'])
