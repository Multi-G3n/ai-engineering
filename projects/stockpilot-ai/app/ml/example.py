"""Synthetic-only ML experiment, trusted reload, fallback and reproducibility checks."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
from datetime import date, timedelta
from tempfile import TemporaryDirectory

from app.backtesting.reporting import json_bytes, reserve_directory
from .config import Config
from .dataset import load_dataset
from .features import feature_row, vector
from .inference import predict
from .models import predict_model, runtime_smoke
from .registry import Registry
from .reporting import write_reports
from .splitting import boundaries
from .training import train

START = date(2025,1,1)
SPAN = 600


def synthetic_export(output, span=SPAN, seed=42):
    from decimal import Decimal
    from app.data_pipeline.export import export_dataset
    from app.data_pipeline.features import engineer, FEATURE_DEFINITIONS
    from app.data_pipeline.validation import quality_report
    if span<100:
        raise ValueError('Synthetic export needs at least 100 days.')
    rows,products = [],[]
    for pid,name in enumerate(('STABLE','TREND','SEASONAL','NONLINEAR','INTERMITTENT','GAPS','SHORT'),1):
        generator = random.Random(seed+pid)
        sku = 'SYNTHETIC-'+name
        products.append(dict(id=pid,sku=sku))
        for n in range(span-40 if pid==7 else 0,span):
            quantity = (10 if pid==1 else n+1 if pid==2 else (0,4,8,12,16,20,24)[n%7] if pid==3 else
                        max(0,round(15+0.0002*n*n+7*math.sin(n/9))) if pid==4 else
                        generator.randint(1,12) if pid==5 and generator.random()<0.2 else 0 if pid==5 else 8)
            status = 'unknown' if pid==6 and n%43==0 else 'incomplete' if pid==6 and n%67==0 else 'complete'
            complete,observed = status=='complete',status!='unknown'
            amount = Decimal(quantity)*Decimal('1.25')
            rows.append(dict(product_id=pid,sku=sku,date=START+timedelta(days=n),
                units_sold=quantity if complete else None,sales_value=amount if complete else None,
                transaction_count=int(quantity>0) if complete else None,
                observed_units_sold=quantity if observed else None,observed_sales_value=amount if observed else None,
                observed_transaction_count=int(quantity>0) if observed else None,coverage_status=status,
                data_source='operational' if observed else 'unknown',is_complete_day=complete))
    features = engineer(rows)
    end = START+timedelta(days=span-1)
    metadata = dict(schema_version='1.0',dataset_kind='retrospective',requested_start=START,requested_end=end,
        effective_start=START,effective_end=end,as_of=end+timedelta(days=1),product_selection=None,
        feature_definitions=FEATURE_DEFINITIONS,row_counts=dict(daily=len(rows),features=len(features)),
        known_limitations=['SYNTHETIC ONLY; no actual business records or production performance inference.'])
    return export_dataset((rows,features,quality_report(rows,features,products),metadata),output)


def verify_reports(output):
    root = Path(output)
    metadata = json.loads((root/'run_metadata.json').read_text(encoding='utf-8'))
    required = {'training_summary.json','training_candidates.csv','validation_metrics.csv','test_metrics.csv',
                'baseline_comparison.csv','ml_predictions.csv','horizon_predictions.csv','model_selection.json'}
    if set(metadata['output_checksums'])!=required:
        raise ValueError('Report file checksum list is incompatible.')
    for name,expected in metadata['output_checksums'].items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest()!=expected:
            raise ValueError('ML report checksum mismatch.')
    selection = (root/'model_selection.json').read_bytes()
    if hashlib.sha256(selection).hexdigest()!=metadata['selection_checksum']:
        raise ValueError('Frozen model-selection checksum mismatch.')
    return metadata


def run_example(output):
    runtime_smoke()
    root = reserve_directory(output)
    dataset_path = synthetic_export(root/'dataset')
    dataset = load_dataset(dataset_path)
    # Default sample thresholds remain unchanged. A three-day origin step bounds reports.
    config = Config(origin_step=3,max_trees=8)
    bounds = boundaries(dataset,test_end=START+timedelta(days=559))
    result = train(dataset,bounds,config)
    registry_root = reserve_directory(root/'models')
    registry = Registry(registry_root,trusted=True)
    manifest = registry.save('synthetic-seed-42',result)
    reports = write_reports(result,root/'reports',manifest)
    verify_reports(reports)
    registry.inspect('synthetic-seed-42')
    assert len(result['models'])>=4
    accepted = [(key,int(h)) for key,decisions in result['summary']['acceptance'].items() for h,d in decisions.items() if d['accepted']]
    rejected = [(key,int(h)) for key,decisions in result['summary']['acceptance'].items() for h,d in decisions.items() if not d['accepted']]
    assert accepted and rejected
    assert all(result['selection']['models'][f'p7-{m}']['selected_parameters'] is None for m in config.models)
    model_id,horizon = accepted[0]
    pid = result['selection']['models'][model_id]['product_id']
    origin = bounds.test_end+timedelta(days=1)
    inference = predict(dataset,pid,origin,horizon,registry,'synthetic-seed-42',model_id)
    assert inference['prediction_status']=='ml_available'
    model,entry,_ = registry.load('synthetic-seed-42',model_id)
    history = {r['date']:r['units_sold'] for r in dataset.rows if r['product_id']==pid}
    features = vector(feature_row(history,origin))
    before = predict_model(result['models'][model_id],features,horizon)[0]
    after = predict_model(model,features,horizon)[0]
    assert before==after
    earlier = predict(dataset,pid,bounds.test_end,horizon,registry,'synthetic-seed-42',model_id)
    assert earlier['forecast_method']=='stockpilot' and earlier['fallback_reason']=='model_information_not_available_at_origin'
    stable = predict(dataset,1,origin,7,registry,'synthetic-seed-42','p1-linear')
    assert stable['prediction_status']=='statistical_fallback' and stable['cumulative_predicted_demand']==70
    missing = predict(dataset,7,START+timedelta(days=SPAN-39),1)
    assert missing['prediction_status']=='unavailable'
    (root/'inference_examples.json').write_bytes(json_bytes(dict(accepted=inference,rejected_fallback=stable,
        earlier_origin_fallback=earlier,insufficient_history=missing)))
    # Refit deterministic linear and seeded forest models for one product, preserving
    # the same bounds and candidate search; compare predictions rather than pickle bytes.
    repeat_config = Config(models=('linear','random_forest'),origin_step=3,max_trees=8)
    repeat = train(dataset,bounds,repeat_config,sku='SYNTHETIC-TREND')
    select = lambda r:[(x['forecast_origin'],x['target_date'],x['horizon_days'],x['forecast_method'],x['predicted_demand'])
                      for x in r['test_daily'] if x['product_id']==2 and x['forecast_method'] in repeat_config.models]
    assert select(result)==select(repeat)
    with TemporaryDirectory(prefix='stockpilot-ml-repro-') as temporary:
        other = write_reports(result,Path(temporary)/'reports',manifest)
        for file in reports.iterdir():
            if file.name=='run_metadata.json':
                left,right = (json.loads(p.read_text(encoding='utf-8')) for p in (file,other/file.name))
                left.pop('generated_at'); right.pop('generated_at')
                assert left==right
            else:
                assert file.read_bytes()==(other/file.name).read_bytes()
    return root,result


def main(argv=None):
    parser = argparse.ArgumentParser(description='Synthetic-only 600-day ML verification; no business database, Gemini or external API access.')
    parser.add_argument('--output-dir',required=True,help='New output directory under an existing trusted parent')
    args = parser.parse_args(argv)
    try:
        root,result = run_example(args.output_dir)
    except (ValueError,OSError,RuntimeError) as exc:
        parser.exit(2,f'Synthetic ML workflow failed: {exc}\n')
    print(f'Verified SYNTHETIC retrospective ML experiment: {root}; {len(result["models"])} trained experimental models, with explicit acceptance/rejection and fallback.')


if __name__=='__main__':
    main()
