"""Optional, offline experimental ML. Importing this package loads no ML libraries."""

SCHEMA_VERSION = "1.0"
FEATURE_SCHEMA_VERSION = "1.0"
STRATEGY = "direct_multioutput_origin_features"
LIMITATIONS = [
    "Retrospective event-date evaluation, not historical point-in-time-safe performance.",
    "Imports, coverage and revisions may postdate simulated origins; current SKU is current metadata.",
    "Recorded sales are not unconstrained demand; stockout losses are unmeasured.",
    "Overlapping horizons are dependent; engineering thresholds do not establish statistical significance.",
    "Synthetic accuracy does not establish production accuracy or guarantee future results.",
    "Models are experimental, never automatically promoted or used by production routes.",
]
