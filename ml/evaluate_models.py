
# ============================================================
# IMPORT LIBRARIES
# ============================================================

from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from sklearn.metrics import accuracy_score, confusion_matrix

from ml.poisson_utils import calculate_match_probabilities


# ============================================================
# CONFIGURATION
# ============================================================

DATA_PATH = Path("data/processed/premier_league_matches.csv")
MODEL_DIR = Path("ml/saved_models")

TEST_SEASON = "2025-2026"

CLASSES = np.array(["A", "D", "H"])


# ============================================================
# LOAD DATASET
# ============================================================

df = pd.read_csv(DATA_PATH)

print("Original dataset shape:", df.shape)


# ============================================================
# LOAD SAVED MODELS AND FEATURES
# ============================================================

original_home_model = joblib.load(
    MODEL_DIR / "home_poisson.joblib"
)

original_away_model = joblib.load(
    MODEL_DIR / "away_poisson.joblib"
)

original_features = joblib.load(
    MODEL_DIR / "feature_columns.joblib"
)

simple_home_model = joblib.load(
    MODEL_DIR / "home_poisson_simple.joblib"
)

simple_away_model = joblib.load(
    MODEL_DIR / "away_poisson_simple.joblib"
)

simple_features = joblib.load(
    MODEL_DIR / "feature_columns_simple.joblib"
)

print("\nModels loaded successfully!")

print("Original model features:", len(original_features))
print("Simplified model features:", len(simple_features))


# ============================================================
# PREPARE THE SAME TEST MATCHES FOR BOTH MODELS
# ============================================================

# Combine the features required by both models.
# This ensures neither model receives an unfair advantage
# from being evaluated on a different set of matches.

required_features = list(
    dict.fromkeys(original_features + simple_features)
)

test_df = df.loc[
    df["Season"] == TEST_SEASON
].copy()

test_df = test_df.dropna(
    subset=required_features
)

print("\nTest season:", TEST_SEASON)
print("Test matches:", len(test_df))

if test_df.empty:
    raise ValueError("No test matches available.")

actual_results = test_df["FTR"].to_numpy()

# Convert actual results to one-hot encoding.
# Class order: Away, Draw, Home.

actual_one_hot = (
    actual_results[:, None] == CLASSES[None, :]
).astype(int)


# ============================================================
# FUNCTION TO EVALUATE A POISSON MODEL
# ============================================================

def evaluate_model(
    name,
    home_model,
    away_model,
    features
):
    # Select features in the exact order used during training.
    X_test = test_df[features]

    # Predict expected goals.
    home_expected_goals = home_model.predict(X_test)
    away_expected_goals = away_model.predict(X_test)

    # Convert expected goals into match result probabilities.
    probabilities = []

    for home_lambda, away_lambda in zip(
        home_expected_goals,
        away_expected_goals
    ):
        home_prob, draw_prob, away_prob = (
            calculate_match_probabilities(
                home_lambda,
                away_lambda
            )
        )

        # Maintain A, D, H class order.
        probabilities.append([
            away_prob,
            draw_prob,
            home_prob
        ])

    probabilities = np.array(probabilities)

    # Select the most likely outcome.
    predicted_results = CLASSES[
        np.argmax(probabilities, axis=1)
    ]

    # Calculate accuracy.
    accuracy = accuracy_score(
        actual_results,
        predicted_results
    )

    # Calculate multiclass Brier score.
    squared_errors = (
        probabilities - actual_one_hot
    ) ** 2

    brier_score = np.sum(
        squared_errors,
        axis=1
    ).mean()

    # Confusion matrix.
    matrix = confusion_matrix(
        actual_results,
        predicted_results,
        labels=CLASSES
    )

    print(f"\n{'=' * 55}")
    print(name)
    print(f"{'=' * 55}")

    print("Number of features:", len(features))
    print(f"Accuracy: {accuracy:.2%}")
    print(f"Brier score: {brier_score:.4f}")

    print("\nConfusion matrix:")

    print(pd.DataFrame(
        matrix,
        index=["Actual A", "Actual D", "Actual H"],
        columns=["Predicted A", "Predicted D", "Predicted H"]
    ))

    print(
        "\nMatches predicted as draws:",
        np.sum(predicted_results == "D")
    )

    return {
        "name": name,
        "accuracy": accuracy,
        "brier_score": brier_score
    }


# ============================================================
# EVALUATE ORIGINAL MODEL
# ============================================================

original_results = evaluate_model(
    "Original Poisson Model (14 Features)",
    original_home_model,
    original_away_model,
    original_features
)


# ============================================================
# EVALUATE SIMPLIFIED MODEL
# ============================================================

simple_results = evaluate_model(
    "Simplified Poisson Model (10 Features)",
    simple_home_model,
    simple_away_model,
    simple_features
)


# ============================================================
# FINAL COMPARISON
# ============================================================

print(f"\n{'=' * 55}")
print("FINAL MODEL COMPARISON")
print(f"{'=' * 55}")

comparison = pd.DataFrame([
    {
        "Model": "Original (14 features)",
        "Accuracy": original_results["accuracy"],
        "Brier Score": original_results["brier_score"]
    },
    {
        "Model": "Simplified (10 features)",
        "Accuracy": simple_results["accuracy"],
        "Brier Score": simple_results["brier_score"]
    }
])

print(comparison.to_string(
    index=False,
    formatters={
        "Accuracy": "{:.2%}".format,
        "Brier Score": "{:.4f}".format
    }
))

# Lower Brier score is better.
if simple_results["brier_score"] < original_results["brier_score"]:
    print(
        "\nThe simplified model has the lower test Brier score."
    )
elif simple_results["brier_score"] > original_results["brier_score"]:
    print(
        "\nThe original model has the lower test Brier score."
    )
else:
    print("\nBoth models have identical test Brier scores.")
