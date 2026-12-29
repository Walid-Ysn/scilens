"""Compare simple forecasting baselines on a real annual-count CSV.

The evaluation uses expanding-window forecasts and never shuffles time. It
compares the last-observation baseline, ordinary least squares, and a
regularized Poisson regression for non-negative count data.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.dummy import DummyRegressor
from sklearn.linear_model import LinearRegression, PoissonRegressor
from sklearn.metrics import mean_absolute_error, mean_poisson_deviance, mean_squared_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

MODEL_NAMES = ("last_value", "linear_ols", "poisson_regressor")


def validate_series(path: Path) -> pd.DataFrame:
    return validate_frame(pd.read_csv(path))


def validate_frame(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"year", "article_count", "query", "source", "language_basis"}
    missing = required - set(frame.columns)
    if missing:
        raise ValueError(f"CSV incomplet : colonnes absentes {sorted(missing)}")
    if frame.empty:
        raise ValueError("Le CSV ne contient aucune observation.")
    if frame["query"].nunique(dropna=False) != 1:
        raise ValueError("Le CSV doit correspondre à une seule requête.")
    if frame["year"].duplicated().any():
        raise ValueError("Une seule ligne par année est attendue.")
    if frame[["year", "article_count"]].isna().any().any():
        raise ValueError("Les années et comptes ne doivent pas être manquants.")
    if (frame["article_count"] < 0).any():
        raise ValueError("Les comptages doivent être non négatifs.")
    if not np.allclose(frame["year"], np.round(frame["year"])):
        raise ValueError("Les années doivent être des entiers.")
    from .data_contract import validate_contract

    validated = validate_contract(frame)
    return validated.sort_values("year").reset_index(drop=True)


def build_model(model_name: str, train_years: np.ndarray, train_counts: np.ndarray):
    features = np.asarray(train_years, dtype=float).reshape(-1, 1)
    counts = np.asarray(train_counts, dtype=float)
    if model_name == "last_value":
        model = DummyRegressor(strategy="constant", constant=float(counts[-1]))
    elif model_name == "linear_ols":
        model = LinearRegression()
    elif model_name == "poisson_regressor":
        model = make_pipeline(StandardScaler(), PoissonRegressor(alpha=0.1, max_iter=1000))
    else:
        raise ValueError(f"Modèle inconnu : {model_name}")
    return model.fit(features, counts)


def predict_one(model_name: str, train_years: np.ndarray, train_counts: np.ndarray, year: int) -> float:
    model = build_model(model_name, train_years, train_counts)
    target_year = np.asarray([[year]], dtype=float)
    return max(0.0, float(model.predict(target_year)[0]))


def compare_models(
    frame: pd.DataFrame,
    minimum_training_years: int = 10,
    horizon: int = 3,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    years = frame["year"].to_numpy(dtype=int)
    counts = frame["article_count"].to_numpy(dtype=float)
    if len(frame) <= minimum_training_years:
        raise ValueError(f"Il faut plus de {minimum_training_years} années pour le backtesting.")
    if horizon < 1:
        raise ValueError("L’horizon doit être supérieur ou égal à un an.")
    names = list(MODEL_NAMES)
    predictions: list[dict[str, int | float | str]] = []
    for train_end in range(minimum_training_years, len(frame)):
        train_years, train_counts = years[:train_end], counts[:train_end]
        for forecast_horizon in range(1, horizon + 1):
            test_index = train_end + forecast_horizon - 1
            if test_index >= len(frame):
                break
            test_year = int(years[test_index])
            for name in names:
                estimate = predict_one(name, train_years, train_counts, test_year)
                predictions.append({
                    "model": name,
                    "forecast_horizon": forecast_horizon,
                    "train_through_year": int(train_years[-1]),
                    "test_year": test_year,
                    "actual_count": float(counts[test_index]),
                    "predicted_count": estimate,
                })
    backtest = pd.DataFrame(predictions)
    metrics: list[dict[str, str | int | float]] = []
    for (name, forecast_horizon), group in backtest.groupby(["model", "forecast_horizon"], sort=False):
        actual = group["actual_count"].to_numpy(dtype=float)
        estimate = np.clip(group["predicted_count"].to_numpy(dtype=float), 1e-6, None)
        metrics.append({
            "model": str(name),
            "forecast_horizon": int(forecast_horizon),
            "test_predictions": int(len(group)),
            "mae": float(mean_absolute_error(actual, estimate)),
            "rmse": float(np.sqrt(mean_squared_error(actual, estimate))),
            "poisson_deviance": float(mean_poisson_deviance(actual, estimate)),
        })
    metric_frame = pd.DataFrame(metrics)
    metric_frame["best_mae_for_horizon"] = metric_frame.groupby("forecast_horizon")["mae"].transform("min").eq(metric_frame["mae"])
    return metric_frame.sort_values(["forecast_horizon", "mae"]).reset_index(drop=True), backtest


def forecast_candidates(frame: pd.DataFrame, horizon: int) -> pd.DataFrame:
    years = frame["year"].to_numpy(dtype=int)
    counts = frame["article_count"].to_numpy(dtype=float)
    future_years = list(range(int(years[-1]) + 1, int(years[-1]) + horizon + 1))
    rows: list[dict[str, str | int | float]] = []
    for model_name in ("last_value", "linear_ols", "poisson_regressor"):
        for year in future_years:
            rows.append({
                "query": str(frame["query"].iloc[0]),
                "year": year,
                "model": model_name,
                "predicted_count": round(predict_one(model_name, years, counts, year), 1),
                "training_through_year": int(years[-1]),
                "warning": "Extrapolation indicative; no uncertainty interval; provider language metadata not text-verified.",
            })
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Comparer des modèles sur une série annuelle réelle SciLens.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--metrics-output", type=Path, required=True)
    parser.add_argument("--backtest-output", type=Path, required=True)
    parser.add_argument("--forecast-output", type=Path, required=True)
    parser.add_argument("--minimum-training-years", type=int, default=10)
    parser.add_argument("--horizon", type=int, default=3)
    args = parser.parse_args()
    if args.horizon < 1 or args.minimum_training_years < 3:
        parser.error("L’horizon doit être >= 1 et le minimum d’années d’apprentissage >= 3.")

    series = validate_series(args.input)
    metrics, backtest = compare_models(series, args.minimum_training_years, args.horizon)
    forecast = forecast_candidates(series, args.horizon)
    for destination, frame in (
        (args.metrics_output, metrics),
        (args.backtest_output, backtest),
        (args.forecast_output, forecast),
    ):
        destination.parent.mkdir(parents=True, exist_ok=True)
        frame.to_csv(destination, index=False)
    print(f"Requête : {series['query'].iloc[0]}")
    print(f"Observations : {len(series)} années ({int(series['year'].min())}–{int(series['year'].max())}); dernière année d’apprentissage : {int(series['year'].max())}.")
    print("Métriques de test chronologique par horizon (expanding window) :")
    print(metrics.to_string(index=False, float_format=lambda value: f"{value:,.2f}"))
    print("Prévisions candidates côte à côte :")
    print(forecast.pivot(index="year", columns="model", values="predicted_count").to_string())
    print("Les scores par horizon ne valident pas à eux seuls une mise en production; aucune incertitude n’est calculée.")


if __name__ == "__main__":
    main()
