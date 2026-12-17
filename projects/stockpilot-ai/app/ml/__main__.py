"""Offline experiment CLI; optional ML imports occur only in invoked workflows."""
import argparse
import hashlib
import json
from pathlib import Path

from app.backtesting.reporting import json_bytes, reserve_directory
from app.backtesting.validation import calendar
from .config import Config, MODEL_TYPES
from .dataset import load_dataset, product_histories
from .models import MLRuntimeBlockedError, OptionalDependencyError


def main(argv=None):
    parser = argparse.ArgumentParser(description='Experimental retrospective ML forecasting. No production integration or external APIs.')
    sub = parser.add_subparsers(dest='command',required=True)
    smoke = sub.add_parser('smoke',help='Verify optional library imports and all four fit/predict runtimes')
    training = sub.add_parser('train',help='Select on expanding development folds, freeze policy, refit, and evaluate final holdout once')
    training.add_argument('--input-dir',required=True)
    training.add_argument('--output-dir',required=True)
    training.add_argument('--registry-dir',required=True,help='Existing controlled local directory for experimental artifacts')
    training.add_argument('--trust-local-registry',action='store_true',required=True,help='Explicitly assert that the local registry and its writers are trusted')
    training.add_argument('--run-id')
    training.add_argument('--sku')
    training.add_argument('--models',choices=MODEL_TYPES,nargs='+',default=list(MODEL_TYPES))
    training.add_argument('--horizons',type=int,nargs='+',default=[1,7,30])
    for name in ('start-date','train-end','validation-end','test-end'):
        training.add_argument('--'+name,type=calendar)
    for name,default in (('seed',42),('min-train-samples',60),('min-validation-origins',15),('min-test-origins',15),
                         ('min-training-span',60),('min-common-samples',15),('folds',2),('origin-step',1),('max-trees',24)):
        training.add_argument('--'+name,type=int,default=default)
    training.add_argument('--min-availability',type=float,default=0.8)
    training.add_argument('--min-improvement-percent',type=float,default=5.0)
    evaluation = sub.add_parser('evaluate',help='Score frozen registry models after their information cutoff; never retune or change acceptance')
    evaluation.add_argument('--input-dir',required=True)
    evaluation.add_argument('--output-dir',required=True)
    evaluation.add_argument('--registry-dir',required=True)
    evaluation.add_argument('--trust-local-registry',action='store_true',required=True)
    evaluation.add_argument('--run-id',required=True)
    evaluation.add_argument('--start-date',type=calendar,required=True)
    evaluation.add_argument('--end-date',type=calendar,required=True)
    evaluation.add_argument('--horizons',type=int,nargs='+',default=[1,7,30])
    evaluation.add_argument('--models',choices=MODEL_TYPES,nargs='+',default=list(MODEL_TYPES))
    evaluation.add_argument('--origin-step',type=int,default=1)
    evaluation.add_argument('--sku')
    prediction = sub.add_parser('predict',help='Standalone trusted-model inference with explicit statistical fallback')
    prediction.add_argument('--input-dir',required=True)
    prediction.add_argument('--output-dir',required=True)
    group = prediction.add_mutually_exclusive_group(required=True)
    group.add_argument('--product-id',type=int)
    group.add_argument('--sku')
    prediction.add_argument('--origin',type=calendar,required=True)
    prediction.add_argument('--horizon',type=int,choices=(1,7,30),required=True)
    prediction.add_argument('--registry-dir')
    prediction.add_argument('--trust-local-registry',action='store_true')
    prediction.add_argument('--run-id')
    prediction.add_argument('--model-id')
    args = parser.parse_args(argv)
    try:
        if args.command=='smoke':
            from .models import runtime_smoke
            print(json_bytes(runtime_smoke()).decode())
        elif args.command=='train':
            from .training import train
            from .registry import Registry
            from .splitting import boundaries
            from .reporting import write_reports
            config = Config(models=tuple(args.models),horizons=tuple(args.horizons),seed=args.seed,
                min_train_samples=args.min_train_samples,min_validation_origins=args.min_validation_origins,
                min_test_origins=args.min_test_origins,min_training_span=args.min_training_span,
                min_common_samples=args.min_common_samples,min_availability=args.min_availability,
                min_improvement_percent=args.min_improvement_percent,folds=args.folds,origin_step=args.origin_step,max_trees=args.max_trees)
            dataset = load_dataset(args.input_dir)
            bounds = boundaries(dataset,args.start_date,args.train_end,args.validation_end,args.test_end)
            registry = Registry(args.registry_dir,trusted=args.trust_local_registry)
            run_id = args.run_id or 'run_'+hashlib.sha256(json_bytes(dict(dataset=dataset.metadata['dataset_checksum'],
                       config=config.to_dict(),bounds=bounds.to_dict(),sku=args.sku))).hexdigest()[:24]
            if Path(args.output_dir).exists() or registry._run(run_id).exists():
                raise FileExistsError('Output/run already exists.')
            result = train(dataset,bounds,config,args.sku)
            manifest = registry.save(run_id,result)
            output = write_reports(result,args.output_dir,manifest)
            print(f'Retrospective experiment exported to {output}; registry run {run_id}; {len(result["models"])} experimental models; no production promotion.')
        elif args.command=='evaluate':
            from .saved_evaluation import evaluate_saved
            from .registry import Registry
            from app.backtesting.reporting import write_reports as write_evaluation
            result = evaluate_saved(load_dataset(args.input_dir),Registry(args.registry_dir,trusted=args.trust_local_registry),
                args.run_id,args.start_date,args.end_date,args.horizons,args.origin_step,args.sku,tuple(args.models))
            print(f'Retrospective frozen-model evaluation: {write_evaluation(result,args.output_dir)}')
        else:
            from .inference import predict
            from .registry import Registry
            dataset = load_dataset(args.input_dir)
            _,products = product_histories(dataset,args.sku)
            pid = args.product_id if args.product_id is not None else next(iter(products),None)
            if pid is None:
                raise ValueError('Selected SKU has no history.')
            registry = Registry(args.registry_dir,trusted=args.trust_local_registry) if args.registry_dir else None
            value = predict(dataset,pid,args.origin,args.horizon,registry,args.run_id,args.model_id)
            target = reserve_directory(args.output_dir)
            (target/'prediction.json').write_bytes(json_bytes(value))
            print(f'{value["prediction_status"]}: {target}')
    except (OptionalDependencyError,MLRuntimeBlockedError) as exc:
        parser.exit(2,str(exc)+'\n')
    except FileExistsError:
        parser.exit(2,'Output or registry run already exists; choose new identifiers/directories.\n')
    except (ValueError,KeyError,TypeError) as exc:
        parser.exit(2,f'ML workflow failed: {exc}\n')
    except (ImportError,OSError):
        parser.exit(2,'ML workflow could not access files or execute its runtime. If Windows blocked execution, stop for authorized IT resolution; do not bypass security controls.\n')


if __name__=='__main__':
    main()
