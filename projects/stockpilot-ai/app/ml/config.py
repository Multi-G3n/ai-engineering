"""Bounded experiments and explicit engineering thresholds."""
from dataclasses import asdict, dataclass
import math

MODEL_TYPES = ('linear', 'ridge', 'random_forest', 'gradient_boosting')


@dataclass(frozen=True)
class Config:
    models: tuple = MODEL_TYPES
    horizons: tuple = (1, 7, 30)
    seed: int = 42
    min_train_samples: int = 60
    min_validation_origins: int = 15
    min_test_origins: int = 15
    min_training_span: int = 60
    min_common_samples: int = 15
    min_availability: float = 0.8
    min_improvement_percent: float = 5.0
    folds: int = 2
    origin_step: int = 1
    max_trees: int = 24

    def __post_init__(self):
        if not self.models or len(set(self.models)) != len(self.models) or any(m not in MODEL_TYPES for m in self.models):
            raise ValueError('Select distinct supported ML models.')
        if not self.horizons or len(set(self.horizons)) != len(self.horizons) or any(type(h) is not int or h not in (1, 7, 30) for h in self.horizons):
            raise ValueError('ML horizons must be distinct selections from 1, 7, 30.')
        for name in ('min_train_samples', 'min_validation_origins', 'min_test_origins', 'min_training_span', 'min_common_samples', 'origin_step'):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= 3660:
                raise ValueError(f'{name} must be an integer between 1 and 3660.')
        if type(self.seed) is not int or not 0 <= self.seed <= 2**32-1:
            raise ValueError('Seed must be a nonnegative 32-bit integer.')
        if type(self.folds) is not int or not 1 <= self.folds <= 3:
            raise ValueError('Expanding validation supports 1–3 folds.')
        if type(self.max_trees) is not int or not 8 <= self.max_trees <= 64:
            raise ValueError('Tree count must be between 8 and 64.')
        if not math.isfinite(self.min_availability) or not 0 <= self.min_availability <= 1:
            raise ValueError('Minimum availability must be a fraction between 0 and 1.')
        if not math.isfinite(self.min_improvement_percent) or not 0 <= self.min_improvement_percent <= 100:
            raise ValueError('Minimum MAE improvement must be between 0 and 100 percent.')

    def to_dict(self):
        return asdict(self)
