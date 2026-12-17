"""Evaluate frozen accepted registry models on dates after their information cutoff."""
from datetime import date

from app.backtesting.baselines import METHODS
from app.backtesting.evaluation import parameters
from .config import MODEL_TYPES
from .dataset import product_histories
from .evaluation import metrics, stage_records
from . import LIMITATIONS


def evaluate_saved(dataset,registry,run_id,start,end,horizons=(1,7,30),origin_step=1,sku=None,models=MODEL_TYPES):
    if not horizons or any(h not in (1,7,30) for h in horizons):
        raise ValueError('Saved-model evaluation supports horizons 1, 7, 30.')
    if not models or len(set(models))!=len(models) or any(m not in MODEL_TYPES for m in models):
        raise ValueError('Select distinct supported ML model types.')
    origins = parameters(start,end,tuple(horizons),METHODS,origin_step,None,1)
    histories,products = product_histories(dataset,sku)
    manifest = registry.inspect(run_id)
    daily,cumulative = [],[]
    for pid,history in sorted(histories.items()):
        loaded = {}
        for kind in models:
            model_id = f'p{pid}-{kind}'
            entry = manifest['models'].get(model_id)
            if entry is not None and start<=date.fromisoformat(entry['information_cutoff']):
                raise ValueError('Saved-model evaluation origins must follow the frozen model information cutoff, including holdout confirmation.')
            if entry is not None and entry['sku']!=products[pid]:
                raise ValueError('Saved model current SKU mapping is incompatible with input data.')
            if entry is not None and any(h in entry['accepted_horizons'] for h in horizons):
                loaded[kind] = registry.load(run_id,model_id)[0]
        for horizon in sorted(horizons):
            fitted,unavailable = {},{}
            for kind in models:
                entry = manifest['models'].get(f'p{pid}-{kind}')
                eligible = entry is not None and horizon in entry['accepted_horizons']
                fitted[kind] = loaded.get(kind) if eligible else None
                if not eligible:
                    unavailable[kind] = 'model_absent_rejected_or_unsupported_for_horizon'
            d,c = stage_records(history,pid,products[pid],origins,end,(horizon,),fitted,unavailable)
            daily.extend(d)
            cumulative.extend({k:v for k,v in r.items() if k!='clipped_predictions'} for r in c)
    sort = lambda r:(r['product_id'],r['forecast_origin'],r['horizon_days'],r['forecast_method'],r.get('target_date',start))
    daily.sort(key=sort); cumulative.sort(key=sort)
    overall,by_product = metrics(daily,cumulative,(*METHODS,*models),horizons,products)
    return dict(daily=daily,cumulative=cumulative,metrics=overall,product_metrics=by_product,
        comparison=dict(classification='retrospective',frozen_registry_run=run_id,no_retuning_or_new_acceptance=True,
                        common_support_metrics=[r for r in overall if r['support']=='common_support']),
        metadata=dict(schema_version='1.0',dataset_checksum=dataset.metadata['dataset_checksum'],
            dataset_schema_version='1.0',classification='retrospective',registry_run=run_id,
            evaluation_start=start,evaluation_end=end,forecast_horizons=sorted(horizons),origin_step=origin_step,
            product_selection=sku,models=list(models),frozen_model_manifest_checksum=__import__('hashlib').sha256(
                (registry._run(run_id)/'manifest.json').read_bytes()).hexdigest(),known_limitations=LIMITATIONS,
            acceptance_policy='Use frozen accepted horizons only; absent/rejected models remain unavailable beside statistical baselines.'))
