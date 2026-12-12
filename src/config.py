"""Typed settings shared by the command-line tools and DVC stages."""

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml


def load_config[T](path: Path, section: str, config_type: type[T]) -> T:
    """Load one section, rejecting missing sections and unknown settings."""
    with path.open(encoding="utf-8") as stream:
        document: Any = yaml.safe_load(stream)
    if not isinstance(document, dict) or not isinstance(document.get(section), dict):
        raise ValueError(f"Expected a '{section}' mapping in {path}")
    try:
        return config_type(**document[section])
    except TypeError as error:
        raise ValueError(f"Invalid '{section}' settings in {path}: {error}") from error


@dataclass(frozen=True)
class PreparationConfig:
    region: int = 3
    date_from: str = "2020-01-01"

    def __post_init__(self) -> None:
        if type(self.region) is not int or self.region < 0:
            raise ValueError("prepare.region must be a nonnegative integer")
        date.fromisoformat(self.date_from)


@dataclass(frozen=True)
class PreprocessingConfig:
    rooms: list[int] = field(default_factory=lambda: [1, 2, 3])
    min_area: float = 10
    max_area: float = 300
    min_price: float = 1_000_000
    max_price: float = 300_000_000
    price_quantile_low: float = 0.01
    price_quantile_high: float = 0.99

    def __post_init__(self) -> None:
        if not self.rooms or any(
            type(room) is not int or room not in (1, 2, 3) for room in self.rooms
        ):
            raise ValueError(
                "preprocess.rooms must contain only supported room counts: 1, 2, 3"
            )
        if not 0 < self.min_area < self.max_area:
            raise ValueError("Expected 0 < preprocess.min_area < preprocess.max_area")
        if not 0 < self.min_price < self.max_price:
            raise ValueError("Expected 0 < preprocess.min_price < preprocess.max_price")
        if not 0 <= self.price_quantile_low < self.price_quantile_high <= 1:
            raise ValueError(
                "Expected 0 <= price_quantile_low < price_quantile_high <= 1"
            )


@dataclass(frozen=True)
class TrainingConfig:
    test_size: float = 0.2
    random_state: int = 42
    cv_folds: int = 5
    max_iter: int = 300
    learning_rate: float = 0.05
    max_leaf_nodes: int = 31

    def __post_init__(self) -> None:
        if not 0 < self.test_size < 1:
            raise ValueError("train.test_size must be between 0 and 1")
        if type(self.random_state) is not int or not 0 <= self.random_state < 2**32:
            raise ValueError("train.random_state must be an integer in [0, 2**32)")
        for name, value, minimum in (
            ("cv_folds", self.cv_folds, 2),
            ("max_iter", self.max_iter, 1),
            ("max_leaf_nodes", self.max_leaf_nodes, 2),
        ):
            if type(value) is not int or value < minimum:
                raise ValueError(f"train.{name} must be an integer >= {minimum}")
        if not self.learning_rate > 0:
            raise ValueError("train.learning_rate must be positive")
