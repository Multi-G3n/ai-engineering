"""Retrospective forecasting evaluation using exported data; no database or API access."""

SCHEMA_VERSION = "1.0"
LIMITATIONS = [
    "Retrospective evaluation: event-date isolation does not establish historical information availability.",
    "Imports and coverage may have been recorded after a simulated origin; historical revisions cannot be reconstructed.",
    "Overlapping origins/horizons reuse observations; samples are not statistically independent.",
    "Accuracy measures observed sales, not unconstrained demand; no guarantee of future production accuracy.",
    "Common-support thresholds are descriptive sample screens, not statistical significance tests.",
]
