"""Trusted-local Joblib registry. Integrity checks never establish artifact trust."""
import hashlib
import json
from pathlib import Path
import re
from datetime import datetime, timezone

from app.backtesting.reporting import json_bytes, reserve_directory
from . import FEATURE_SCHEMA_VERSION, SCHEMA_VERSION, STRATEGY, LIMITATIONS
from .features import schema
from .models import MLRuntimeBlockedError, dependencies, versions

RUN = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z')
MODEL = re.compile(r'p[1-9][0-9]*-(linear|ridge|random_forest|gradient_boosting)\Z')
DOCUMENTS = ('feature_schema.json','training_metadata.json','evaluation_summary.json')


def checked_path(path):
    target = Path(path).absolute()
    if '..' in target.parts or any(p.is_symlink() or (hasattr(p,'is_junction') and p.is_junction()) for p in (target,*target.parents)):
        raise ValueError('Registry paths must not traverse parents, symlinks or junctions.')
    return target


class Registry:
    def __init__(self, root, *, trusted=False):
        self.root = checked_path(root)
        if not self.root.is_dir():
            raise ValueError('Configure an existing trusted local registry directory with controlled write access.')
        self.trusted = trusted

    def _run(self, run_id):
        if not isinstance(run_id,str) or not RUN.fullmatch(run_id):
            raise ValueError('Invalid registry run identifier.')
        return checked_path(self.root/run_id)

    def save(self, run_id, result):
        if not self.trusted:
            raise ValueError('Registry writes require an explicitly trusted local directory.')
        modules = dependencies()
        target = reserve_directory(self._run(run_id))
        documents = dict(feature_schema=schema(),training_metadata=result['metadata'],evaluation_summary=result['summary'])
        for key,value in documents.items():
            (target/(key+'.json')).write_bytes(json_bytes(value))
        entries = {}
        for model_id,model in sorted(result['models'].items()):
            if not MODEL.fullmatch(model_id):
                raise ValueError('Invalid model identifier.')
            selection = result['selection']['models'][model_id]
            decision = result['summary']['acceptance'][model_id]
            name = model_id+'.joblib'
            modules['joblib'].dump(model,target/name,compress=3)
            entries[model_id] = dict(model_id=model_id,product_id=selection['product_id'],sku=selection['sku'],
                model_type=selection['model_type'],artifact=name,hyperparameters=selection['selected_parameters'],
                supported_horizons=sorted(result['metadata']['config']['horizons']),
                accepted_horizons=[int(h) for h,d in decision.items() if d['accepted']],
                acceptance=decision,training_cutoff=result['metadata']['boundaries']['validation_end'],
                information_cutoff=result['metadata']['boundaries']['test_end'])
        checksums = {path.name:hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(target.iterdir())}
        manifest = dict(schema_version=SCHEMA_VERSION,feature_schema_version=FEATURE_SCHEMA_VERSION,strategy=STRATEGY,
            run_id=run_id,created_at=datetime.now(timezone.utc).isoformat(),runtime=result['metadata']['runtime'],
            dataset_checksum=result['metadata']['dataset_checksum'],dataset_schema_version='1.0',classification='retrospective',
            seed=result['metadata']['seed'],models=entries,checksums=checksums,
            known_limitations=LIMITATIONS,trust_policy='Joblib executes code. Load only from an explicitly trusted controlled local registry. Checksums are integrity, not authentication.')
        (target/'manifest.json').write_bytes(json_bytes(manifest))
        return manifest

    def inspect(self, run_id):
        """Verify every path and digest before any Joblib deserialization."""
        if not self.trusted:
            raise ValueError('Refusing untrusted artifacts: explicitly configure a trusted local registry.')
        target = self._run(run_id)
        try:
            manifest_path = checked_path(target/'manifest.json')
            manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        except (OSError,UnicodeError,json.JSONDecodeError):
            raise ValueError('Cannot read registry manifest.') from None
        if (not isinstance(manifest,dict) or manifest.get('schema_version')!=SCHEMA_VERSION or
            manifest.get('feature_schema_version')!=FEATURE_SCHEMA_VERSION or manifest.get('strategy')!=STRATEGY or
            manifest.get('run_id')!=run_id or manifest.get('classification')!='retrospective' or
            manifest.get('dataset_schema_version')!='1.0'):
            raise ValueError('Incompatible model, feature schema, strategy, or registry identity.')
        entries,checksums = manifest.get('models'),manifest.get('checksums')
        if not isinstance(entries,dict) or not isinstance(checksums,dict):
            raise ValueError('Invalid model registry manifest.')
        expected = set(DOCUMENTS)
        for model_id,entry in entries.items():
            if not MODEL.fullmatch(model_id) or not isinstance(entry,dict) or entry.get('artifact')!=model_id+'.joblib' or entry.get('model_id')!=model_id:
                raise ValueError('Unexpected model artifact path or identifier.')
            expected.add(model_id+'.joblib')
        if set(checksums)!=expected or {p.name for p in target.iterdir()}!=expected|{'manifest.json'}:
            raise ValueError('Registry contains missing or unexpected files.')
        for name,expected_hash in checksums.items():
            path = checked_path(target/name)
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=expected_hash:
                raise ValueError('Registry artifact checksum mismatch.')
        feature_schema = json.loads((target/'feature_schema.json').read_text(encoding='utf-8'))
        if feature_schema != schema():
            raise ValueError('Registry feature allowlist/schema mismatch.')
        training = json.loads((target/'training_metadata.json').read_text(encoding='utf-8'))
        summary = json.loads((target/'evaluation_summary.json').read_text(encoding='utf-8'))
        try:
            if (training['dataset_checksum']!=manifest['dataset_checksum'] or summary['dataset_checksum']!=manifest['dataset_checksum'] or
                    training['runtime']!=manifest['runtime'] or training['classification']!='retrospective'):
                raise ValueError('Registry training identity metadata is inconsistent.')
            for model_id,entry in entries.items():
                if (f"p{entry['product_id']}-{entry['model_type']}"!=model_id or
                        entry['supported_horizons']!=sorted(training['config']['horizons']) or
                        entry['training_cutoff']!=training['boundaries']['validation_end'] or
                        entry['information_cutoff']!=training['boundaries']['test_end'] or
                        sorted(entry['accepted_horizons'])!=sorted(int(h) for h,d in summary['acceptance'][model_id].items() if d['accepted'])):
                    raise ValueError('Registry model eligibility metadata is inconsistent.')
        except (KeyError,TypeError):
            raise ValueError('Registry model eligibility metadata is incomplete.') from None
        runtime = versions()
        saved = manifest.get('runtime')
        if (not isinstance(saved,dict) or saved.get('libraries')!=runtime['libraries'] or
                str(saved.get('python','')).split('.')[:2]!=runtime['python'].split('.')[:2]):
            raise ValueError('Model runtime versions are incompatible; use the verified training environment.')
        return manifest

    def load(self, run_id, model_id):
        if not isinstance(model_id,str) or not MODEL.fullmatch(model_id):
            raise ValueError('Model selection must be a registry identifier, never an arbitrary artifact path.')
        manifest = self.inspect(run_id)
        if model_id not in manifest['models']:
            raise ValueError('Model is absent from this registry run.')
        modules = dependencies()
        path = checked_path(self._run(run_id)/(model_id+'.joblib'))
        try:
            model = modules['joblib'].load(path)
        except (ImportError,OSError):
            raise MLRuntimeBlockedError('Trusted model loading failed or was blocked; stop for authorized IT resolution.') from None
        regressor = getattr(model,'named_steps',{}).get('regressor')
        if getattr(regressor,'n_features_in_',None)!=len(schema()['names']):
            raise ValueError('Loaded model input dimension is incompatible with the feature schema.')
        kind = manifest['models'][model_id]['model_type']
        expected = dict(linear='LinearRegression',ridge='Ridge',random_forest='RandomForestRegressor',gradient_boosting='MultiOutputRegressor')
        if type(regressor).__name__!=expected[kind]:
            raise ValueError('Loaded estimator type is incompatible with the manifest.')
        return model, manifest['models'][model_id], manifest
