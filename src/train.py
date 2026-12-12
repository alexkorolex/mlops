"""Train and compare regressors, saving artifacts for DVC and the Flask service."""

import argparse
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from numpy.typing import NDArray
from sklearn.compose import TransformedTargetRegressor
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_absolute_percentage_error
from sklearn.model_selection import GroupKFold, GroupShuffleSplit, cross_val_score

from service.predict import FEATURES
from src.config import PreprocessingConfig, TrainingConfig, load_config
from src.preprocess import preprocess


@dataclass(frozen=True)
class TrainingData:
    features: NDArray[np.float64]
    target: NDArray[np.float64]
    groups: NDArray[np.str_]

    @classmethod
    def from_frame(cls, frame: pd.DataFrame) -> "TrainingData":
        missing = {*FEATURES, "price", "group"}.difference(frame.columns)
        if missing:
            raise ValueError(f"Missing training columns: {', '.join(sorted(missing))}")
        features = frame[list(FEATURES)].to_numpy(dtype=np.float64)
        target = frame["price"].to_numpy(dtype=np.float64)
        if not len(frame) or frame["group"].isna().any():
            raise ValueError(
                "Training data must contain rows with nonempty house groups"
            )
        if (
            not np.isfinite(features).all()
            or not np.isfinite(target).all()
            or (target <= 0).any()
        ):
            raise ValueError(
                "Training features must be finite and prices must be finite and positive"
            )
        return cls(features, target, frame["group"].to_numpy(dtype=str))

    def subset(self, indices: NDArray[np.intp]) -> "TrainingData":
        return TrainingData(
            self.features[indices], self.target[indices], self.groups[indices]
        )

    def split(self, config: TrainingConfig) -> tuple["TrainingData", "TrainingData"]:
        if len(np.unique(self.groups)) < 2:
            raise ValueError("Holdout requires at least two distinct house groups")
        splitter = GroupShuffleSplit(
            n_splits=1, test_size=config.test_size, random_state=config.random_state
        )
        train_indices, test_indices = next(
            splitter.split(self.features, self.target, self.groups)
        )
        train, test = self.subset(train_indices), self.subset(test_indices)
        if len(np.unique(train.groups)) < config.cv_folds:
            raise ValueError(
                f"Training split needs at least {config.cv_folds} house groups for CV"
            )
        return train, test


class ModelTrainer:
    def __init__(self, config: TrainingConfig) -> None:
        self._config = config
        self._logger = logging.getLogger(__name__)

    def fit(self, data: TrainingData) -> tuple[Any, dict[str, Any]]:
        train, test = data.split(self._config)
        self._logger.info(
            "event=training_started rows=%d train_rows=%d test_rows=%d cv_folds=%d seed=%d",
            len(data.target),
            len(train.target),
            len(test.target),
            self._config.cv_folds,
            self._config.random_state,
        )
        candidates = self._candidates()
        metrics = {
            name: self._evaluate(name, model, train, test)
            for name, model in candidates.items()
        }
        best = min(
            (name for name in candidates if name != "baseline_const"),
            key=lambda name: metrics[name]["test_mae"],
        )
        self._logger.info(
            "event=model_selected model=%s test_mae=%s", best, metrics[best]["test_mae"]
        )
        final = candidates[best].fit(data.features, data.target)
        return final, {"best": best, "n_samples": len(data.target), "metrics": metrics}

    def _candidates(self) -> dict[str, Any]:
        config = self._config
        return {
            "baseline_const": DummyRegressor(strategy="median"),
            "lin_reg": LinearRegression(),
            "lin_reg_log": self._log_target(LinearRegression()),
            "gbm_log": self._log_target(
                HistGradientBoostingRegressor(
                    max_iter=config.max_iter,
                    learning_rate=config.learning_rate,
                    max_leaf_nodes=config.max_leaf_nodes,
                    random_state=config.random_state,
                )
            ),
        }

    @staticmethod
    def _log_target(model: Any) -> TransformedTargetRegressor:
        return TransformedTargetRegressor(
            regressor=model, func=np.log, inverse_func=np.exp
        )

    def _evaluate(
        self,
        name: str,
        model: Any,
        train: TrainingData,
        test: TrainingData,
    ) -> dict[str, float | int | None]:
        self._logger.info("event=candidate_started model=%s", name)
        cv_mae = None if name == "baseline_const" else self._cv_mae(model, train)
        model.fit(train.features, train.target)
        prediction = model.predict(test.features)
        metrics = {
            "cv_mae": cv_mae,
            "test_mae": round(mean_absolute_error(test.target, prediction)),
            "test_mape": round(
                mean_absolute_percentage_error(test.target, prediction), 4
            ),
        }
        self._logger.info(
            "event=candidate_finished model=%s metrics=%s", name, json.dumps(metrics)
        )
        return metrics

    def _cv_mae(self, model: Any, train: TrainingData) -> int:
        scores = cross_val_score(
            model,
            train.features,
            train.target,
            groups=train.groups,
            cv=GroupKFold(self._config.cv_folds),
            scoring="neg_mean_absolute_error",
            error_score="raise",
        )
        return round(float(-scores.mean()))


def save_artifacts(
    model: Any,
    report: dict[str, Any],
    model_path: Path,
    metrics_path: Path,
) -> None:
    model_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_path)
    metrics_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    logging.getLogger(__name__).info(
        "event=artifacts_saved model=%s metrics=%s", model_path, metrics_path
    )


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--params", type=Path, default=Path("params.yaml"))
    parser.add_argument("--data", type=Path, default=Path("data/raw/flats.csv"))
    parser.add_argument("--model-out", type=Path, default=Path("models/model.pkl"))
    parser.add_argument("--metrics-out", type=Path, default=Path("models/metrics.json"))
    parser.add_argument(
        "--processed-out", type=Path, default=Path("data/processed/train.csv")
    )
    parser.add_argument(
        "--prepared", action="store_true", help="Read preprocessed features directly"
    )
    return parser.parse_args()


def main() -> None:
    args = parse_arguments()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s"
    )
    try:
        config = load_config(args.params, "train", TrainingConfig)
        frame = pd.read_csv(args.data)
        if not args.prepared:
            preprocessing = load_config(args.params, "preprocess", PreprocessingConfig)
            frame = preprocess(frame, preprocessing)
            args.processed_out.parent.mkdir(parents=True, exist_ok=True)
            frame.to_csv(args.processed_out, index=False)
        model, report = ModelTrainer(config).fit(TrainingData.from_frame(frame))
        save_artifacts(model, report, args.model_out, args.metrics_out)
    except Exception:
        logging.getLogger(__name__).exception("event=training_failed")
        raise


if __name__ == "__main__":
    main()
