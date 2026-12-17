"""Bounded expanding validation, frozen selections, development refit, final holdout."""
import hashlib
from datetime import timedelta

from app.backtesting.baselines import METHODS
from app.backtesting.metrics import accuracy, decimal_math
from app.backtesting.reporting import json_bytes
from . import LIMITATIONS, STRATEGY
from .config import Config
from .dataset import product_histories
from .evaluation import acceptance, metrics, paired, select_baseline, stage_records
from .features import FEATURES, schema
from .models import (MLRuntimeBlockedError, build_model, candidates, dependencies,
                     required_samples, versions)
from .splitting import calendar_origins, samples, validation_folds


def fit_candidate(model_type, parameters, data, config):
    minimum = required_samples(model_type,parameters,len(FEATURES),config)
    reasons = []
    if data['usable_samples'] < minimum:
        reasons.append('insufficient_training_samples')
    if data['training_span_days'] < config.min_training_span:
        reasons.append('insufficient_training_span')
    report = {k:v for k,v in data.items() if k not in ('X','y','origins')}
    report.update(required_samples=minimum, readiness_reasons=reasons,
                  first_training_origin=min(data['origins'], default=None), last_training_origin=max(data['origins'], default=None))
    if reasons:
        return None, report
    model = build_model(model_type,parameters,config.seed)
    try:
        labels = [row[0] for row in data['y']] if model_type=='random_forest' and len(data['y'][0])==1 else data['y']
        model.fit(data['X'],labels)
    except (ImportError,OSError):
        raise MLRuntimeBlockedError('Model fit failed or was blocked at runtime; stop for authorized IT resolution.') from None
    except ValueError:
        report['readiness_reasons'] = ['model_fit_failed']
        return None, report
    return model, report


def _merge(records, daily):
    key = lambda r: (r['product_id'],r['forecast_origin'],r['horizon_days'],r['forecast_method'],*((r['target_date'],) if daily else ()))
    unique = {key(r):r for r in records}
    return [unique[k] for k in sorted(unique)]


@decimal_math
def train(dataset, bounds, config=None, sku=None):
    config = config or Config()
    dependencies()
    histories, products = product_histories(dataset,sku)
    if not products:
        raise ValueError('No products available for training.')
    folds = validation_folds(bounds,config.folds)
    max_horizon = max(config.horizons)
    candidate_reports, selections, all_val_daily, all_val_cumulative = [], {}, [], []
    model_types = [m for m in ('linear','ridge','random_forest','gradient_boosting') if m in config.models]
    # Only development dates enter sampling, fitting, candidate scoring and selection.
    for pid,history in sorted(histories.items()):
        fold_data = [samples(history,bounds.start,start-timedelta(days=1),max_horizon) for start,_ in folds]
        for kind in model_types:
            best = None
            for candidate_index,parameters in enumerate(candidates(kind,config)):
                val_daily, val_cumulative, readiness = [], [], []
                for fold_index,((start,end),data) in enumerate(zip(folds,fold_data)):
                    model, ready = fit_candidate(kind,parameters,data,config)
                    readiness.append(dict(fold=fold_index+1,training_cutoff=start-timedelta(days=1),**ready))
                    d,c = stage_records(history,pid,products[pid],calendar_origins(start,end,config.origin_step),end,
                                        config.horizons,{kind:model})
                    val_daily.extend(d)
                    val_cumulative.extend(c)
                scored = [r for r in val_cumulative if r['forecast_method']==kind and r['horizon_days']==max_horizon and r['evaluation_eligible']]
                score = accuracy((r['total_actual_demand'],r['total_predicted_demand']) for r in scored)
                ready = all(not r['readiness_reasons'] for r in readiness) and len(scored)>=config.min_validation_origins
                candidate = dict(product_id=pid,sku=products[pid],model_type=kind,candidate_index=candidate_index,
                    parameters=parameters,seed=config.seed,primary_horizon=max_horizon,validation_metrics=score,
                    eligible_for_selection=ready,fold_readiness=readiness,
                    unavailable_reason=None if ready else 'insufficient_training_or_validation_observations')
                candidate_reports.append(candidate)
                if ready and (best is None or score['mae'] < best['candidate']['validation_metrics']['mae']):
                    best = dict(candidate=candidate,daily=val_daily,cumulative=val_cumulative)
            model_id = f'p{pid}-{kind}'
            if best is None:
                # Baselines and explicit unavailable ML rows still participate in reports.
                d,c = [],[]
                for start,end in folds:
                    fd,fc = stage_records(history,pid,products[pid],calendar_origins(start,end,config.origin_step),end,
                                           config.horizons,{kind:None},{kind:'insufficient_training_or_validation_observations'})
                    d.extend(fd); c.extend(fc)
                selections[model_id] = dict(model_id=model_id,product_id=pid,sku=products[pid],model_type=kind,
                    selected_parameters=None,validation_metrics=None,readiness='insufficient_training_or_validation_observations')
            else:
                d,c = best['daily'],best['cumulative']
                chosen = best['candidate']
                selections[model_id] = dict(model_id=model_id,product_id=pid,sku=products[pid],model_type=kind,
                    selected_parameters=chosen['parameters'],validation_metrics=chosen['validation_metrics'],readiness='ready',
                    fold_readiness=chosen['fold_readiness'])
            all_val_daily.extend(d)
            all_val_cumulative.extend(c)
    val_daily = _merge(all_val_daily,True)
    val_cumulative = _merge(all_val_cumulative,False)
    challengers = {str(pid):{str(h):select_baseline(val_cumulative,pid,h) for h in sorted(config.horizons)} for pid in products}
    for selection in selections.values():
        pid,kind = selection['product_id'],selection['model_type']
        decisions = {}
        for horizon in sorted(config.horizons):
            baseline = challengers[str(pid)][str(horizon)]['method']
            comparison = paired(val_cumulative,pid,kind,baseline,horizon)
            decisions[str(horizon)] = dict(baseline=baseline,comparison=comparison,
                decision=acceptance(comparison,config,config.min_validation_origins,selection['readiness']=='ready'))
        selection['validation_decisions'] = decisions
    frozen = dict(config=config.to_dict(),boundaries=bounds.to_dict(),folds=[dict(start=s,end=e,training_cutoff=s-timedelta(days=1)) for s,e in folds],
        selection_rule='Minimum validation cumulative MAE at maximum configured horizon; candidate order breaks ties.',
        baseline_challengers=challengers,models=selections,selection_cutoff=bounds.validation_end,
        final_test_used_for_selection=False,strategy=STRATEGY)
    selection_checksum = hashlib.sha256(json_bytes(frozen)).hexdigest()
    # The policy, candidate configurations, and baseline challengers are frozen above.
    # Refit selected models on development only, then score the holdout once.
    trained, refit_reports, test_daily, test_cumulative = {},{},[],[]
    test_start = bounds.validation_end+timedelta(days=1)
    for pid,history in sorted(histories.items()):
        refit = samples(history,bounds.start,bounds.validation_end,max_horizon)
        fitted = {}
        for kind in model_types:
            model_id = f'p{pid}-{kind}'
            parameters = selections[model_id]['selected_parameters']
            if parameters is not None:
                model,report = fit_candidate(kind,parameters,refit,config)
            else:
                model,report = None,dict(usable_samples=refit['usable_samples'],readiness_reasons=['no_validation_selection'])
            fitted[kind] = model
            refit_reports[model_id] = report
            if model is not None:
                trained[model_id] = model
        d,c = stage_records(history,pid,products[pid],calendar_origins(test_start,bounds.test_end,config.origin_step),bounds.test_end,
                            config.horizons,fitted)
        test_daily.extend(d)
        test_cumulative.extend(c)
    methods = (*METHODS,*model_types)
    val_metrics,val_product_metrics = metrics(val_daily,val_cumulative,methods,config.horizons,products)
    test_metrics,test_product_metrics = metrics(test_daily,test_cumulative,methods,config.horizons,products)
    decisions, comparisons = {},[]
    for model_id,selection in selections.items():
        pid,kind = selection['product_id'],selection['model_type']
        decisions[model_id] = {}
        for horizon in sorted(config.horizons):
            validation = selection['validation_decisions'][str(horizon)]
            comparison = paired(test_cumulative,pid,kind,validation['baseline'],horizon)
            confirmation = acceptance(comparison,config,config.min_test_origins,model_id in trained)
            accepted = validation['decision']['accepted'] and confirmation['accepted']
            decisions[model_id][str(horizon)] = dict(accepted=accepted,
                reasons=sorted(set(validation['decision']['reasons']+confirmation['reasons'])),
                validation_accepted=validation['decision']['accepted'],test_confirmation=confirmation,
                baseline=validation['baseline'],test_comparison=comparison)
            for stage, paired_result in (('validation',validation['comparison']),('test',comparison)):
                comparisons.append(dict(stage=stage,product_id=pid,sku=products[pid],model_type=kind,horizon_days=horizon,
                    baseline=validation['baseline'],pairwise_common_samples=paired_result['sample_count'],
                    ml_mae=paired_result['ml_metrics']['mae'],baseline_mae=paired_result['baseline_metrics']['mae'],
                    relative_mae_improvement_percent=paired_result['relative_mae_improvement_percent'],
                    forecast_availability=paired_result['forecast_availability']))
    summary = dict(dataset_checksum=dataset.metadata['dataset_checksum'],classification='retrospective',
        total_products=len(products),trained_models=len(trained),config=config.to_dict(),boundaries=bounds.to_dict(),
        feature_schema=schema(),refit_readiness=refit_reports,acceptance=decisions,
        missing_observations={str(pid):dict(total_days=len(h),complete_days=sum(v is not None for v in h.values()),
                                           missing_targets=sum(v is None for v in h.values())) for pid,h in histories.items()},
        no_production_promotion=True,known_limitations=LIMITATIONS)
    metadata = dict(schema_version='1.0',dataset_schema_version=dataset.metadata['schema_version'],
        dataset_checksum=dataset.metadata['dataset_checksum'],classification='retrospective',strategy=STRATEGY,
        runtime=versions(),seed=config.seed,selection_checksum=selection_checksum,config=config.to_dict(),
        boundaries=bounds.to_dict(),feature_schema=schema(),known_limitations=LIMITATIONS,
        clipping_counts={stage:sum(r['clipped_predictions'] for r in records if r['horizon_days']==max_horizon)
                         for stage,records in (('validation',val_cumulative),('test',test_cumulative))})
    return dict(models=trained,candidates=candidate_reports,selection=frozen,summary=summary,metadata=metadata,
        validation_daily=val_daily,validation_cumulative=val_cumulative,test_daily=test_daily,test_cumulative=test_cumulative,
        validation_metrics=val_metrics,validation_product_metrics=val_product_metrics,
        test_metrics=test_metrics,test_product_metrics=test_product_metrics,comparisons=comparisons)
