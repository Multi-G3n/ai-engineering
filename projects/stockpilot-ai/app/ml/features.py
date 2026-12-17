"""One-product, origin-only allowlisted features. No simulated/target coverage."""
from datetime import date, timedelta
import math
from statistics import mean, stdev

from . import FEATURE_SCHEMA_VERSION, STRATEGY

FEATURES = ('day_of_week', 'day_of_month', 'month', 'is_weekend',
            'lag_1', 'lag_7', 'lag_14', 'lag_28',
            *(name for n in (7, 14, 28) for name in
              (f'completed_days_{n}', f'rolling_mean_{n}', f'rolling_std_{n}')))
PHASE7_DEFINITIONS = {
    'calendar': 'day_of_week Monday=0; day_of_month; month; is_weekend Saturday/Sunday',
    'lags': 'Exact preceding calendar dates: 1, 7, 14, 28; complete targets only',
    'rolling': 'Preceding 7/14/28 calendar days, excluding target; all days complete required; sample standard deviation (ddof=1)',
    'coverage': 'Number of completed targets in preceding 7/14/28 calendar days',
}


def schema():
    return dict(version=FEATURE_SCHEMA_VERSION, names=list(FEATURES), strategy=STRATEGY,
                missing_policy='Drop origin if any allowlisted feature is unavailable; no imputation.',
                definitions=PHASE7_DEFINITIONS, product_ids_are_predictors=False)


def feature_row(history, origin):
    if type(origin) is not date:
        raise ValueError('Feature origin must be a calendar date.')
    row = dict(day_of_week=origin.weekday(), day_of_month=origin.day, month=origin.month,
               is_weekend=int(origin.weekday() >= 5))
    def prior(offset):
        if origin.toordinal() <= offset:
            return None
        value = history.get(origin-timedelta(days=offset))
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError('Feature history requires verified nonnegative integer demand or null.')
        return value
    for lag in (1, 7, 14, 28):
        row[f'lag_{lag}'] = prior(lag)
    for window in (7, 14, 28):
        values = [prior(i) for i in range(1, window+1)]
        count = sum(v is not None for v in values)
        row[f'completed_days_{window}'] = count
        row[f'rolling_mean_{window}'] = mean(values) if count == window else None
        row[f'rolling_std_{window}'] = stdev(values) if count == window else None
    return row


def vector(row, names=FEATURES):
    if tuple(names) != FEATURES:
        raise ValueError('Feature schema/allowlist mismatch; prohibited predictors are not allowed.')
    if set(row) != set(FEATURES):
        raise ValueError('Feature row must contain exactly the explicit allowlist.')
    if any(row[name] is None for name in FEATURES):
        return None
    result = [float(row[name]) for name in FEATURES]
    if not all(math.isfinite(v) for v in result):
        raise ValueError('Features must be finite.')
    return result
