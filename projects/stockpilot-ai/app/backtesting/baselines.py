"""Origin-frozen statistical baselines. Inputs are one product's calendar-day targets."""
from datetime import date, timedelta
from decimal import Decimal

from .metrics import decimal_math

METHODS = ("stockpilot", "naive", "seasonal_naive", "moving_average_7",
           "moving_average_14", "moving_average_28")
OBSERVATION_REQUIREMENTS = {
    "stockpilot": "At least 7 complete days in preceding 28 calendar days; average only complete targets",
    "naive": "Immediately preceding calendar day complete; repeat that value for all leads",
    "seasonal_naive": "Required seasonal slots from preceding 7 calendar days complete; repeat those slots",
    **{f"moving_average_{n}": f"All preceding {n} calendar days complete; fixed mean for all leads"
       for n in (7, 14, 28)},
}


@decimal_math
def forecast(history, origin, horizon, method):
    """Return (daily Decimal predictions or None, reason). Never read keys >= origin."""
    if method not in METHODS:
        raise ValueError("Unknown forecast method.")
    if type(origin) is not date or type(horizon) is not int or not 1 <= horizon <= 366:
        raise ValueError("Forecast requires a date origin and horizon between 1 and 366.")
    if origin.toordinal() <= 28:
        return None, "insufficient_calendar_history"

    def previous(offset):
        value = history.get(origin - timedelta(days=offset))
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
            raise ValueError("Demand must be finite and nonnegative.")
        result = Decimal(str(value))
        if not result.is_finite() or result < 0:
            raise ValueError("Demand must be finite and nonnegative.")
        return result

    if method == "seasonal_naive":
        values = [previous(7 - lead % 7) for lead in range(horizon)]
        if any(v is None for v in values):
            return None, "missing_required_seasonal_observation"
        return values, None
    if method == "naive":
        value = previous(1)
        return ([value] * horizon, None) if value is not None else (None, "missing_previous_calendar_day")
    window = 28 if method == "stockpilot" else int(method.rsplit("_", 1)[1])
    values = [previous(i) for i in range(1, window + 1)]
    available = [v for v in values if v is not None]
    minimum = 7 if method == "stockpilot" else window
    if len(available) < minimum:
        return None, "insufficient_complete_history"
    average = sum(available, Decimal(0)) / Decimal(len(available))
    return [average] * horizon, None
