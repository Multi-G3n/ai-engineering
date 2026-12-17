"""Optional offline ML: synthetic labels, temporal isolation, trust, and fallback."""
import copy
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from app.ml.config import Config
from app.ml.dataset import load_dataset, product_histories
from app.ml.evaluation import acceptance, paired, stage_records
from app.ml.example import START, synthetic_export, verify_reports
from app.ml.features import FEATURES, feature_row, schema, vector
from app.ml.inference import predict
from app.ml.models import (MLRuntimeBlockedError, OptionalDependencyError, build_model,
                           candidates, dependencies, postprocess, predict_model, required_samples)
from app.ml.registry import Registry
from app.ml.reporting import write_reports
from app.ml.splitting import Boundaries, boundaries, samples, validation_folds
from app.ml.training import fit_candidate, train


@pytest.fixture(scope='module')
def experiment(tmp_path_factory):
    try:
        dependencies()
    except OptionalDependencyError:
        pytest.skip('Optional ML dependencies are not installed')
    root = tmp_path_factory.mktemp('ml-experiment')
    source = synthetic_export(root/'dataset',span=210)
    dataset = load_dataset(source)
    bounds = boundaries(dataset)
    config = Config(horizons=(1,7),min_train_samples=20,min_validation_origins=5,min_test_origins=5,
                    min_training_span=20,min_common_samples=5,origin_step=3,max_trees=8)
    result = train(dataset,bounds,config,sku='SYNTHETIC-TREND')
    registry_root = root/'models'
    registry_root.mkdir()
    registry = Registry(registry_root,trusted=True)
    manifest = registry.save('test-run',result)
    return dict(root=root,source=source,dataset=dataset,bounds=bounds,config=config,result=result,
                registry=registry,manifest=manifest)


@pytest.fixture
def registry_copy(experiment,tmp_path):
    root = tmp_path/'models'
    shutil.copytree(experiment['registry'].root,root)
    return Registry(root,trusted=True)


def test_optional_dependencies_clear_error(monkeypatch):
    original = importlib.import_module
    def missing(name,*args,**kwargs):
        if name=='sklearn':
            raise ModuleNotFoundError('synthetic missing library',name='sklearn')
        return original(name,*args,**kwargs)
    monkeypatch.setattr(importlib,'import_module',missing)
    with pytest.raises(OptionalDependencyError,match='requirements-ml'):
        dependencies()


def test_simulated_runtime_block_is_fatal_not_fallback(monkeypatch):
    def blocked(*args,**kwargs):
        raise OSError('synthetic runtime policy failure')
    monkeypatch.setattr(importlib,'import_module',blocked)
    with pytest.raises(MLRuntimeBlockedError,match='authorized IT'):
        dependencies()


def test_dataset_compatibility_and_nulls(experiment):
    dataset = experiment['dataset']
    assert dataset.metadata['schema_version']=='1.0' and dataset.metadata['ml_features_validated']
    assert any(r['units_sold']==0 for r in dataset.rows)
    assert all(r['units_sold'] is None for r in dataset.rows if r['coverage_status']!='complete')


def change_features(root,modify,definitions=None):
    import csv,io
    path = root/'demand_features.csv'
    reader = csv.DictReader(io.StringIO(path.read_text()))
    fields,rows = reader.fieldnames,list(reader)
    modify(rows)
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer,fieldnames=fields,lineterminator='\n')
    writer.writeheader(); writer.writerows(rows)
    contents = buffer.getvalue().encode()
    path.write_bytes(contents)
    metadata = json.loads((root/'dataset_metadata.json').read_text())
    metadata['file_checksums']['demand_features.csv'] = hashlib.sha256(contents).hexdigest()
    metadata['dataset_checksum'] = hashlib.sha256((root/'daily_demand.csv').read_bytes()+contents).hexdigest()
    if definitions is not None:
        metadata['feature_definitions'] = definitions
    (root/'dataset_metadata.json').write_text(json.dumps(metadata))


@pytest.mark.parametrize('field,value',[('lag_1','999'),('rolling_mean_7','999'),('rolling_std_14','999'),
    ('completed_days_28','27'),('day_of_week','99'),('is_weekend','False')])
def test_rehashed_feature_corruption_rejected(experiment,tmp_path,field,value):
    source = tmp_path/'dataset'
    shutil.copytree(experiment['source'],source)
    change_features(source,lambda rows:rows[60].update({field:value}))
    with pytest.raises(ValueError,match='feature|count'):
        load_dataset(source)


def test_incompatible_feature_definitions_and_checksum(experiment,tmp_path):
    source = tmp_path/'dataset'
    shutil.copytree(experiment['source'],source)
    change_features(source,lambda rows:None,definitions={'invalid':'future labels'})
    with pytest.raises(ValueError,match='definitions'):
        load_dataset(source)
    (source/'daily_demand.csv').write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='checksum'):
        load_dataset(source)


def test_feature_allowlist_and_missing_policy():
    origin = START+timedelta(days=60)
    history = {START+timedelta(days=n):n for n in range(80)}
    row = feature_row(history,origin)
    assert set(row)==set(FEATURES) and not {'units_sold','product_id','coverage_status','observed_units_sold'}&set(FEATURES)
    assert row['lag_1']==59 and row['lag_28']==32 and row['completed_days_28']==28
    assert vector(row) is not None
    with pytest.raises(ValueError,match='allowlist'):
        vector(dict(row,units_sold=60))
    with pytest.raises(ValueError,match='allowlist'):
        vector(row,(*FEATURES,'product_id'))
    history[origin-timedelta(days=2)] = None
    assert feature_row(history,origin)['completed_days_7']==6
    assert vector(feature_row(history,origin)) is None


def test_target_future_demand_and_coverage_cannot_change_origin_features():
    origin = START+timedelta(days=60)
    history = {START+timedelta(days=n):n for n in range(100)}
    expected = feature_row(history,origin)
    for day in history:
        if day>=origin:
            history[day] = None if day.day%2 else 9999
    assert feature_row(history,origin)==expected


def test_chronological_splits_and_purged_labels(experiment):
    bounds = experiment['bounds']
    assert bounds.start<=bounds.train_end<bounds.validation_end<bounds.test_end
    history = product_histories(experiment['dataset'],'SYNTHETIC-TREND')[0][2]
    data = samples(history,bounds.start,bounds.train_end,7)
    assert data['label_end']<=bounds.train_end
    assert max(data['origins'])+timedelta(days=6)<=bounds.train_end
    assert data['purged_boundary']==6
    assert all(row[0]>=1 for row in data['y'])
    folds = validation_folds(bounds,2)
    assert folds[0][0]==bounds.train_end+timedelta(days=1)
    assert folds[1][0]==folds[0][1]+timedelta(days=1)


def test_unknown_targets_never_become_zero_but_verified_zeros_train():
    history = {START+timedelta(days=n):0 for n in range(120)}
    data = samples(history,START,START+timedelta(days=119),7)
    assert data['X'] and all(all(v==0 for v in row) for row in data['y'])
    history[START+timedelta(days=80)] = None
    data = samples(history,START,START+timedelta(days=119),7)
    assert data['missing_targets']==7 and data['missing_features']>28


@pytest.mark.parametrize('kwargs',[dict(models=()),dict(models=('unknown',)),dict(horizons=(2,)),dict(horizons=(1,1)),
    dict(min_train_samples=0),dict(seed=-1),dict(max_trees=1000),dict(folds=4),dict(min_availability=float('nan')),
    dict(min_improvement_percent=101)])
def test_config_validation(kwargs):
    with pytest.raises(ValueError):
        Config(**kwargs)


@pytest.mark.parametrize('kind',['linear','ridge','random_forest','gradient_boosting'])
def test_all_models_trained_with_bounded_candidates(experiment,kind):
    model = experiment['result']['models']['p2-'+kind]
    assert model['regressor'].n_features_in_==len(FEATURES)
    settings = candidates(kind,experiment['config'])
    assert 1<=len(settings)<=3
    if kind=='random_forest':
        assert model['regressor'].n_jobs==1 and model['regressor'].n_estimators==8
    if kind=='gradient_boosting':
        assert model['regressor'].n_jobs==1 and len(model['regressor'].estimators_)==7


def test_training_only_preprocessing_and_model_specific_readiness(experiment):
    import numpy as np
    history = product_histories(experiment['dataset'],'SYNTHETIC-TREND')[0][2]
    data = samples(history,experiment['bounds'].start,experiment['bounds'].validation_end,7)
    model = experiment['result']['models']['p2-linear']
    assert np.allclose(model['scale'].mean_,np.asarray(data['X']).mean(axis=0))
    config = replace(experiment['config'],min_train_samples=1)
    assert required_samples('linear',{},len(FEATURES),config)==len(FEATURES)+1
    assert required_samples('random_forest',{'min_samples_leaf':3},len(FEATURES),config)==6
    low = dict(data,X=data['X'][:3],y=data['y'][:3],origins=data['origins'][:3],usable_samples=3,training_span_days=3)
    fitted,report = fit_candidate('linear',{},low,experiment['config'])
    assert fitted is None and 'insufficient_training_samples' in report['readiness_reasons']


def test_hyperparameters_selected_by_validation_only(experiment):
    result = experiment['result']
    assert result['selection']['final_test_used_for_selection'] is False
    for kind in experiment['config'].models:
        rows = [r for r in result['candidates'] if r['model_type']==kind and r['eligible_for_selection']]
        selected = result['selection']['models']['p2-'+kind]
        assert selected['validation_metrics']['mae']==min(r['validation_metrics']['mae'] for r in rows)
    assert result['metadata']['selection_checksum']==hashlib.sha256(__import__('app.backtesting.reporting',fromlist=['json_bytes']).json_bytes(result['selection'])).hexdigest()


def test_final_test_does_not_change_selection_refit_or_first_origin(experiment):
    dataset = copy.deepcopy(experiment['dataset'])
    cutoff = experiment['bounds'].validation_end
    for row in dataset.rows:
        if row['date']>cutoff and row['units_sold'] is not None:
            row['units_sold'] += 10000
    config = replace(experiment['config'],models=('linear',))
    before = train(experiment['dataset'],experiment['bounds'],config,sku='SYNTHETIC-TREND')
    after = train(dataset,experiment['bounds'],config,sku='SYNTHETIC-TREND')
    assert before['selection']==after['selection']
    assert before['models']['p2-linear']['scale'].mean_.tolist()==after['models']['p2-linear']['scale'].mean_.tolist()
    origin = cutoff+timedelta(days=1)
    values = lambda r:[x['predicted_demand'] for x in r['test_daily'] if x['forecast_origin']==origin and x['forecast_method']=='linear']
    assert values(before)==values(after)


def test_seed_reproducibility_and_cross_product_isolation(experiment):
    config = replace(experiment['config'],models=('random_forest',))
    dataset = copy.deepcopy(experiment['dataset'])
    for row in dataset.rows:
        if row['product_id']!=2 and row['units_sold'] is not None:
            row['units_sold'] = 999999
    repeat = train(dataset,experiment['bounds'],config,sku='SYNTHETIC-TREND')
    values = lambda r:[x['predicted_demand'] for x in r['test_daily'] if x['forecast_method']=='random_forest']
    assert values(experiment['result'])==values(repeat)
    assert set(repeat['summary']['missing_observations'])=={'2'}


def test_direct_multi_day_future_actuals_do_not_update_predictions(experiment):
    history = product_histories(experiment['dataset'],'SYNTHETIC-TREND')[0][2]
    origin = experiment['bounds'].validation_end+timedelta(days=1)
    model = experiment['result']['models']['p2-linear']
    before = stage_records(history,2,'SYNTHETIC-TREND',[origin],origin+timedelta(days=6),(1,7),{'linear':model})
    changed = {day:(None if day.day%2 else 99999) if day>=origin else value for day,value in history.items()}
    after = stage_records(changed,2,'SYNTHETIC-TREND',[origin],origin+timedelta(days=6),(1,7),{'linear':model})
    values = lambda pair:[r['predicted_demand'] for r in pair[0] if r['forecast_method']=='linear']
    assert values(before)==values(after)
    assert before[1][-1]['total_predicted_demand'] is not None


@pytest.mark.parametrize('bad',[float('nan'),float('inf'),-float('inf'),None,True])
def test_invalid_predictions_rejected(bad):
    with pytest.raises(ValueError):
        postprocess([bad])


def test_negative_clipping_and_fractional_policy():
    assert postprocess([-1.5,0,2.25])==([0.0,0.0,2.25],1)


def test_common_support_metrics_and_baseline_parity(experiment):
    from app.backtesting.baselines import forecast
    result = experiment['result']
    history = product_histories(experiment['dataset'],'SYNTHETIC-TREND')[0][2]
    row = next(r for r in result['test_cumulative'] if r['forecast_method']=='stockpilot' and r['horizon_days']==7)
    values,_ = forecast(history,row['forecast_origin'],7,'stockpilot')
    assert row['total_predicted_demand']==sum(values)
    common = [r for r in result['test_metrics'] if r['support']=='common_support' and r['scope']=='cumulative' and r['horizon_days']==7]
    assert len({r['sample_count'] for r in common})==1 and common[0]['sample_count']>0
    comparison = paired(result['test_cumulative'],2,'linear','naive',7)
    assert comparison['sample_count']>0 and comparison['relative_mae_improvement_percent']>95


def test_acceptance_rejection_and_undefined_baseline_improvement():
    config = Config()
    comparison = dict(sample_count=20,forecast_availability=Decimal(1),relative_mae_improvement_percent=Decimal(10))
    assert acceptance(comparison,config,15)['accepted']
    assert not acceptance(dict(comparison,sample_count=1),config,15)['accepted']
    assert not acceptance(dict(comparison,relative_mae_improvement_percent=Decimal(4)),config,15)['accepted']
    assert 'undefined_relative_improvement' in acceptance(dict(comparison,relative_mae_improvement_percent=None),config,15)['reasons']
    assert not acceptance(dict(comparison,forecast_availability=Decimal('.5')),config,15)['accepted']


@pytest.mark.parametrize('kind',['linear','ridge','random_forest','gradient_boosting'])
def test_registry_roundtrip_trusted_local(experiment,kind):
    registry = experiment['registry']
    loaded,entry,manifest = registry.load('test-run','p2-'+kind)
    history = product_histories(experiment['dataset'],'SYNTHETIC-TREND')[0][2]
    features = vector(feature_row(history,experiment['bounds'].test_end))
    assert predict_model(loaded,features,7)==predict_model(experiment['result']['models']['p2-'+kind],features,7)
    assert entry['information_cutoff']==experiment['bounds'].test_end.isoformat()
    assert manifest['classification']=='retrospective'


def edit_manifest(registry,modify):
    path = registry.root/'test-run'/'manifest.json'
    manifest = json.loads(path.read_text())
    modify(manifest)
    path.write_text(json.dumps(manifest))


@pytest.mark.parametrize('kind',['checksum','traversal','unexpected','model_schema','feature_schema','runtime'])
def test_registry_rejects_before_deserialization(registry_copy,monkeypatch,kind):
    import joblib
    monkeypatch.setattr(joblib,'load',lambda *a,**k:pytest.fail('Must reject before pickle deserialization'))
    if kind=='checksum':
        with (registry_copy.root/'test-run'/'p2-linear.joblib').open('ab') as stream:
            stream.write(b'corruption')
    elif kind=='traversal':
        edit_manifest(registry_copy,lambda m:m['models']['p2-linear'].update(artifact='../outside.joblib'))
    elif kind=='unexpected':
        (registry_copy.root/'test-run'/'unexpected.txt').write_text('unused')
    elif kind=='model_schema':
        edit_manifest(registry_copy,lambda m:m.update(schema_version='999'))
    elif kind=='feature_schema':
        edit_manifest(registry_copy,lambda m:m.update(feature_schema_version='999'))
    else:
        edit_manifest(registry_copy,lambda m:m['runtime']['libraries'].update({'scikit-learn':'0.0'}))
    with pytest.raises(ValueError):
        registry_copy.load('test-run','p2-linear')


def test_untrusted_and_user_controlled_paths_rejected(experiment):
    root = experiment['registry'].root
    with pytest.raises(ValueError,match='untrusted'):
        Registry(root).load('test-run','p2-linear')
    with pytest.raises(ValueError):
        experiment['registry'].load('../escape','p2-linear')
    with pytest.raises(ValueError):
        experiment['registry'].load('test-run','../model.joblib')
    with pytest.raises(FileExistsError):
        experiment['registry'].save('test-run',experiment['result'])


def test_inference_eligibility_provenance_and_fallback(experiment,registry_copy):
    dataset,bounds = experiment['dataset'],experiment['bounds']
    origin = bounds.test_end+timedelta(days=1)
    value = predict(dataset,2,origin,7,registry_copy,'test-run','p2-linear')
    assert value['prediction_status']=='ml_available' and value['model_version']=='test-run/p2-linear'
    earlier = predict(dataset,2,bounds.test_end,7,registry_copy,'test-run','p2-linear')
    assert earlier['prediction_status']=='statistical_fallback'
    assert earlier['fallback_reason']=='model_information_not_available_at_origin'
    rejected_id = next(key for key,entry in registry_copy.inspect('test-run')['models'].items() if 7 not in entry['accepted_horizons'])
    rejected = predict(dataset,2,origin,7,registry_copy,'test-run',rejected_id)
    assert rejected['forecast_method']=='stockpilot' and rejected['fallback_reason']=='model_not_accepted_for_horizon'


def test_fallback_missing_and_optional_dependency_paths(experiment,monkeypatch):
    origin = START+timedelta(days=50)
    plain = predict(experiment['dataset'],2,origin,7)
    assert plain['prediction_status']=='statistical_fallback' and plain['model_version'] is None
    missing = predict(experiment['dataset'],7,START+timedelta(days=171),1)
    assert missing['prediction_status']=='unavailable' and missing['daily_predicted_demand'] is None
    class Missing:
        def inspect(self,*args): raise OptionalDependencyError('synthetic unavailable')
    result = predict(experiment['dataset'],2,origin,7,Missing(),'run','model')
    assert result['fallback_reason']=='optional_ml_dependencies_unavailable'
    class Blocked:
        def inspect(self,*args): raise MLRuntimeBlockedError('synthetic blocked')
    with pytest.raises(MLRuntimeBlockedError):
        predict(experiment['dataset'],2,origin,7,Blocked(),'run','model')


def test_reproducible_reports_checksums_and_no_overwrite(experiment,tmp_path):
    a = write_reports(experiment['result'],tmp_path/'a',experiment['manifest'])
    b = write_reports(experiment['result'],tmp_path/'b',experiment['manifest'])
    verify_reports(a)
    for path in a.iterdir():
        if path.name=='run_metadata.json':
            left,right = (json.loads(p.read_text()) for p in (path,b/path.name))
            left.pop('generated_at'); right.pop('generated_at')
            assert left==right
        else:
            assert path.read_bytes()==(b/path.name).read_bytes()
    with pytest.raises(FileExistsError):
        write_reports(experiment['result'],a)
    with pytest.raises(ValueError):
        write_reports(experiment['result'],tmp_path/'..'/'escape')


def test_application_import_without_any_ml_dependencies(tmp_path):
    script = '''
import sys, importlib.abc
class BlockML(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in {'numpy','scipy','sklearn','joblib'}:
            raise AssertionError('Optional ML imported during normal application startup')
sys.meta_path.insert(0,BlockML())
import app.main
assert 'app.ml' not in sys.modules
'''
    environment = dict(os.environ,DATABASE_URL=f"sqlite:///{tmp_path/'must-not-exist.db'}")
    result = subprocess.run([sys.executable,'-c',script],capture_output=True,text=True,env=environment)
    assert result.returncode==0,result.stderr
    assert not (tmp_path/'must-not-exist.db').exists()


@pytest.mark.parametrize('command',['train','evaluate','predict'])
def test_cli_help_is_dependency_lazy(command):
    result = subprocess.run([sys.executable,'-m','app.ml',command,'--help'],capture_output=True,text=True)
    assert result.returncode==0 and 'usage:' in result.stdout


def test_cli_config_validation(experiment,tmp_path,capsys):
    from app.ml.__main__ import main
    with pytest.raises(SystemExit) as exc:
        main(['train','--input-dir',str(experiment['source']),'--output-dir',str(tmp_path/'unused'),
              '--registry-dir',str(experiment['registry'].root),'--trust-local-registry','--horizons','999'])
    assert exc.value.code==2 and not (tmp_path/'unused').exists()
    assert 'horizons' in capsys.readouterr().err


def test_generated_ml_outputs_ignored():
    project = Path(__file__).resolve().parents[1]
    for path in ('models/experiment/model.joblib','ml-runs/example/reports/ml_predictions.csv','datasets/example/daily_demand.csv'):
        assert subprocess.run(['git','check-ignore',path],cwd=project,capture_output=True).returncode==0


def test_frozen_registry_evaluation_after_information_cutoff(experiment,tmp_path):
    from app.ml.saved_evaluation import evaluate_saved
    from app.backtesting.reporting import write_reports as write_evaluation
    bounds = experiment['bounds']
    with pytest.raises(ValueError,match='information cutoff'):
        evaluate_saved(experiment['dataset'],experiment['registry'],'test-run',bounds.test_end,bounds.test_end,
                       horizons=(1,),sku='SYNTHETIC-TREND',models=('linear',))
    # A later origin may have unavailable actuals, but its frozen ML path remains valid.
    origin = bounds.test_end+timedelta(days=1)
    result = evaluate_saved(experiment['dataset'],experiment['registry'],'test-run',origin,origin+timedelta(days=6),
                            horizons=(1,7),sku='SYNTHETIC-TREND',models=('linear',))
    assert any(r['forecast_available'] for r in result['daily'] if r['forecast_method']=='linear')
    assert result['comparison']['no_retuning_or_new_acceptance']
    assert (write_evaluation(result,tmp_path/'evaluate')/'forecast_metrics.csv').exists()


def test_registry_parent_and_link_guards(tmp_path,monkeypatch):
    root = tmp_path/'models'
    root.mkdir()
    with pytest.raises(ValueError):
        Registry(root/'..'/'escape',trusted=True)
    original = Path.is_symlink
    monkeypatch.setattr(Path,'is_symlink',lambda p:p==root or original(p))
    with pytest.raises(ValueError,match='symlinks'):
        Registry(root,trusted=True)


def test_full_synthetic_workflow(tmp_path):
    from app.ml.example import run_example
    root,result = run_example(tmp_path/'synthetic')
    verify_reports(root/'reports')
    assert result['summary']['trained_models']==20
    assert result['summary']['acceptance']['p1-linear']['7']['accepted'] is False
    assert result['summary']['acceptance']['p2-linear']['7']['accepted'] is True
    assert (root/'inference_examples.json').exists()


def test_verified_one_day_only_training_all_four_models(experiment):
    config = replace(experiment['config'],horizons=(1,))
    result = train(experiment['dataset'],experiment['bounds'],config,sku='SYNTHETIC-TREND')
    assert set(result['models'])=={'p2-'+kind for kind in config.models}
    rows = [r for r in result['test_daily'] if r['forecast_method'] in config.models]
    assert rows and all(r['forecast_available'] for r in rows)
