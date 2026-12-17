"""Lazy optional imports, bounded estimators and identical prediction postprocessing."""
import importlib
from importlib.metadata import version, PackageNotFoundError
import math
import platform

from .config import MODEL_TYPES


class OptionalDependencyError(RuntimeError):
    pass


class MLRuntimeBlockedError(RuntimeError):
    pass


def dependencies():
    try:
        return {name: importlib.import_module(name) for name in ('numpy', 'scipy', 'sklearn', 'joblib')}
    except ModuleNotFoundError as exc:
        if (exc.name or '').split('.')[0] in ('numpy', 'scipy', 'sklearn', 'joblib'):
            raise OptionalDependencyError('Optional ML dependencies are unavailable. Install the verified requirements-ml.txt in an authorized environment.') from None
        raise MLRuntimeBlockedError('ML runtime import failed. Stop and have authorized IT review the environment; do not bypass Windows controls.') from None
    except (ImportError, OSError):
        raise MLRuntimeBlockedError('ML runtime import was blocked or failed. Stop for authorized IT resolution; do not modify security controls.') from None


def versions():
    try:
        libraries = {name: version(name) for name in ('numpy', 'scipy', 'scikit-learn', 'joblib')}
    except PackageNotFoundError:
        raise OptionalDependencyError('Optional ML dependency metadata is unavailable.') from None
    return dict(python=platform.python_version(), libraries=libraries)


def candidates(model_type, config):
    if model_type not in MODEL_TYPES:
        raise ValueError('Unsupported ML model type.')
    if model_type == 'linear':
        return [dict(fit_intercept=True)]
    if model_type == 'ridge':
        return [dict(alpha=alpha) for alpha in (0.1, 1.0, 10.0)]
    if model_type == 'random_forest':
        return [dict(n_estimators=config.max_trees, max_depth=depth, min_samples_leaf=2) for depth in (4, 8)]
    return [dict(n_estimators=config.max_trees, max_depth=2, min_samples_leaf=3, learning_rate=rate) for rate in (0.05, 0.1)]


def build_model(model_type, parameters, seed):
    dependencies()
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.linear_model import LinearRegression, Ridge
    from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor
    from sklearn.multioutput import MultiOutputRegressor
    if model_type == 'linear':
        regressor = LinearRegression(n_jobs=1, **parameters)
    elif model_type == 'ridge':
        regressor = Ridge(solver='svd', **parameters)
    elif model_type == 'random_forest':
        regressor = RandomForestRegressor(random_state=seed, n_jobs=1, **parameters)
    elif model_type == 'gradient_boosting':
        regressor = MultiOutputRegressor(GradientBoostingRegressor(random_state=seed, **parameters), n_jobs=1)
    else:
        raise ValueError('Unsupported ML model type.')
    return Pipeline([('scale', StandardScaler() if model_type in ('linear', 'ridge') else 'passthrough'),
                     ('regressor', regressor)])


def required_samples(model_type, parameters, feature_count, config):
    floor = feature_count+1 if model_type in ('linear', 'ridge') else 2*parameters.get('min_samples_leaf', 1)
    return max(config.min_train_samples, floor)


def postprocess(values):
    result, clipped = [], 0
    for value in values:
        if isinstance(value, bool):
            raise ValueError('ML predictions must be finite numeric values.')
        try:
            prediction = float(value)
        except (TypeError,ValueError,OverflowError):
            raise ValueError('ML predictions must be finite numeric values.') from None
        if not math.isfinite(prediction):
            raise ValueError('ML produced a non-finite prediction.')
        if prediction < 0:
            prediction = 0.0
            clipped += 1
        result.append(prediction)
    return result, clipped


def predict_model(model, vector, horizon):
    try:
        prediction = model.predict([vector])[0]
    except (ImportError, OSError):
        raise MLRuntimeBlockedError('ML prediction runtime failed or was blocked; stop for authorized IT resolution.') from None
    if not hasattr(prediction,'__len__'):
        prediction = [prediction]
    if len(prediction) < horizon:
        raise ValueError('Model does not support the requested forecast horizon.')
    return postprocess(prediction[:horizon])


def runtime_smoke():
    modules = dependencies()
    try:
        importlib.import_module('scipy.linalg._linalg_pythran')
        np = modules['numpy']
        X = np.arange(40, dtype=float).reshape(-1, 1)
        y = np.column_stack((2*X[:, 0]+1, 2*X[:, 0]+2))
        from .config import Config
        config = Config(max_trees=8)
        results = {}
        for kind in MODEL_TYPES:
            model = build_model(kind, candidates(kind, config)[0], config.seed)
            model.fit(X, y)
            values, _ = postprocess(model.predict(X[-1:])[0])
            assert len(values) == 2
            results[kind] = 'passed'
        return dict(runtime=versions(), models=results, scipy_pythran='passed')
    except (ImportError, OSError):
        raise MLRuntimeBlockedError('ML runtime smoke failed or was blocked. Stop for authorized IT resolution; do not bypass enterprise controls.') from None
