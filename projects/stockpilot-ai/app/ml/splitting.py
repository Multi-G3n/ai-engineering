"""Calendar boundaries, expanding validation and boundary-purged direct labels."""
from dataclasses import dataclass
from datetime import date, timedelta

from .features import feature_row, vector


@dataclass(frozen=True)
class Boundaries:
    start: date
    train_end: date
    validation_end: date
    test_end: date

    def __post_init__(self):
        if any(type(d) is not date for d in (self.start, self.train_end, self.validation_end, self.test_end)) or not self.start <= self.train_end < self.validation_end < self.test_end:
            raise ValueError('Require start <= train_end < validation_end < test_end.')
        if (self.test_end-self.start).days >= 3660:
            raise ValueError('ML experiments are limited to 3660 calendar days.')

    def to_dict(self):
        return dict(start=self.start, train_end=self.train_end, validation_start=self.train_end+timedelta(days=1),
                    validation_end=self.validation_end, test_start=self.validation_end+timedelta(days=1), test_end=self.test_end)


def boundaries(dataset, start=None, train_end=None, validation_end=None, test_end=None):
    if not dataset.rows:
        raise ValueError('Cannot split an empty dataset.')
    dates = [r['date'] for r in dataset.rows]
    start, test_end = start or min(dates), test_end or max(dates)
    if start < min(dates) or test_end > max(dates) or start > test_end:
        raise ValueError('Split bounds must lie within the exported dataset span.')
    if (train_end is None) != (validation_end is None):
        raise ValueError('Supply both training and validation end dates, or neither.')
    span = (test_end-start).days+1
    if train_end is None:
        train_end = start+timedelta(days=int(span*0.6)-1)
        validation_end = start+timedelta(days=int(span*0.8)-1)
    return Boundaries(start, train_end, validation_end, test_end)


def validation_folds(bounds, count):
    start = bounds.train_end+timedelta(days=1)
    days = (bounds.validation_end-start).days+1
    if days < count:
        raise ValueError('Validation span is shorter than the requested fold count.')
    return [(start+timedelta(days=days*i//count), start+timedelta(days=days*(i+1)//count-1)) for i in range(count)]


def calendar_origins(start, end, step=1):
    return [start+timedelta(days=i) for i in range(0, (end-start).days+1, step)]


def samples(history, start, cutoff, max_horizon):
    """All labels T..T+H-1 must be complete and dated <= the training cutoff."""
    X, y, origins, stats = [], [], [], dict(missing_features=0, missing_targets=0, purged_boundary=0)
    for origin in calendar_origins(start, cutoff):
        if origin+timedelta(days=max_horizon-1) > cutoff:
            stats['purged_boundary'] += 1
            continue
        targets = [history.get(origin+timedelta(days=i)) for i in range(max_horizon)]
        if any(v is None for v in targets):
            stats['missing_targets'] += 1
            continue
        features = vector(feature_row(history, origin))
        if features is None:
            stats['missing_features'] += 1
            continue
        X.append(features)
        y.append(targets)
        origins.append(origin)
    return dict(X=X, y=y, origins=origins, usable_samples=len(X),
                training_span_days=(origins[-1]-origins[0]).days+1 if origins else 0,
                label_end=max((d+timedelta(days=max_horizon-1) for d in origins), default=None), **stats)
