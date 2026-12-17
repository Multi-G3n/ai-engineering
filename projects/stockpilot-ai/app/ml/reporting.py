"""Structured, deterministic experiment reports; trusted artifacts are stored separately."""
import hashlib
import json
from datetime import datetime, timezone

from app.backtesting.reporting import csv_bytes, json_bytes, reserve_directory, DAILY, CUMULATIVE, METRICS


def write_reports(result,output,manifest=None):
    candidates = []
    for row in result['candidates']:
        metrics = row['validation_metrics']
        candidates.append(dict(product_id=row['product_id'],sku=row['sku'],model_type=row['model_type'],
            candidate_index=row['candidate_index'],parameters=json.dumps(row['parameters'],sort_keys=True),seed=row['seed'],
            primary_horizon=row['primary_horizon'],validation_samples=metrics['sample_count'],validation_mae=metrics['mae'],
            validation_rmse=metrics['rmse'],validation_wape=metrics['wape'],validation_bias=metrics['mean_bias'],
            eligible_for_selection=row['eligible_for_selection'],unavailable_reason=row['unavailable_reason'],
            fold_readiness=json_bytes(row['fold_readiness']).decode().strip()))
    candidate_fields = ('product_id','sku','model_type','candidate_index','parameters','seed','primary_horizon',
                        'validation_samples','validation_mae','validation_rmse','validation_wape','validation_bias',
                        'eligible_for_selection','unavailable_reason','fold_readiness')
    metric_rows = lambda stage:[dict(aggregation='overall',product_id=None,sku=None,**r) for r in result[stage+'_metrics']]+[
        dict(aggregation='product',**r) for r in result[stage+'_product_metrics']]
    metric_fields = ('aggregation','product_id','sku',*METRICS)
    daily = [dict(stage=stage,**r) for stage in ('validation','test') for r in result[stage+'_daily']]
    cumulative = [dict(stage=stage,**r) for stage in ('validation','test') for r in result[stage+'_cumulative']]
    comparison_fields = ('stage','product_id','sku','model_type','horizon_days','baseline','pairwise_common_samples',
                         'ml_mae','baseline_mae','relative_mae_improvement_percent','forecast_availability')
    files = {
        'training_summary.json':json_bytes(result['summary']),
        'training_candidates.csv':csv_bytes(candidates,candidate_fields),
        'validation_metrics.csv':csv_bytes(metric_rows('validation'),metric_fields),
        'test_metrics.csv':csv_bytes(metric_rows('test'),metric_fields),
        'baseline_comparison.csv':csv_bytes(result['comparisons'],comparison_fields),
        'ml_predictions.csv':csv_bytes(daily,('stage',*DAILY)),
        'horizon_predictions.csv':csv_bytes(cumulative,('stage',*CUMULATIVE,'clipped_predictions')),
        'model_selection.json':json_bytes(result['selection']),
    }
    metadata = dict(result['metadata'],generated_at=datetime.now(timezone.utc).isoformat(),
        registry_run_id=manifest['run_id'] if manifest else None,
        artifact_checksums=manifest['checksums'] if manifest else {},
        output_checksums={name:hashlib.sha256(contents).hexdigest() for name,contents in files.items()},
        checksum_policy='SHA-256 of other report files; no recursive metadata checksum.',
        fallback_policy='Explicit standalone StockPilot fallback if ML is unavailable/rejected/incompatible; no production route changes.')
    files['run_metadata.json'] = json_bytes(metadata)
    target = reserve_directory(output)
    for name,contents in files.items():
        with (target/name).open('xb') as stream:
            stream.write(contents)
    return target
