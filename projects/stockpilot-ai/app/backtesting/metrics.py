"""Unrounded Decimal errors and aggregate accuracy metrics; undefined values are null."""
from decimal import Context, Decimal, localcontext
from functools import wraps

DEFINITIONS = {
    "mae": "mean(abs(actual - predicted))",
    "rmse": "sqrt(mean((actual - predicted)^2))",
    "wape": "100 * sum(abs(actual - predicted)) / sum(abs(actual)); null when denominator zero",
    "mean_bias": "mean(predicted - actual); positive means overforecasting",
    "percentage_bias": "100 * sum(predicted - actual) / sum(actual); null when denominator zero",
}


def decimal_math(function):
    """Keep reproducibility independent of a caller's mutable Decimal context."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        with localcontext(Context(prec=28)):
            return function(*args, **kwargs)
    return wrapped


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("Demand values must be finite nonnegative numbers.")
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError("Demand values must be finite nonnegative numbers.")
    return result


def errors(actual, predicted):
    actual, predicted = number(actual), number(predicted)
    difference = predicted - actual
    return abs(difference), difference * difference


@decimal_math
def accuracy(pairs):
    """Pairs are (actual, predicted). Nulls must be excluded explicitly by the evaluator."""
    pairs = [(number(a), number(p)) for a, p in pairs]
    count = len(pairs)
    if not count:
        return dict(sample_count=0, **{key: None for key in DEFINITIONS})
    actual_sum = sum((a for a, _ in pairs), Decimal(0))
    abs_sum = sum((abs(p-a) for a, p in pairs), Decimal(0))
    squared = sum(((p-a)**2 for a, p in pairs), Decimal(0))
    bias = sum((p-a for a, p in pairs), Decimal(0))
    return dict(sample_count=count, mae=abs_sum/count, rmse=(squared/count).sqrt(),
                wape=100*abs_sum/actual_sum if actual_sum else None,
                mean_bias=bias/count, percentage_bias=100*bias/actual_sum if actual_sum else None)
