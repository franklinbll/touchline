
# ============================================================
# IMPORT LIBRARIES
# ============================================================

from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from sklearn.linear_model import PoissonRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import accuracy_score, confusion_matrix

from ml.poisson_utils import calculate_match_probabilities


# ============================================================
# LOAD THE PROCESSED DATASET
# ============================================================

df = pd.read_csv("data/processed/premier_league_matches.csv")

print("Original dataset shape:", df.shape)


# ============================================================
# SELECT FEATURES
# ============================================================

# Use 10 pre-match features.
# Remove the four shots-related features because our
# current football-data.org API does not provide them.

feature_columns = [
    "HomeLast5Points",
    "AwayLast5Points",
    "HomeLast5HomePoints",
    "AwayLast5AwayPoints",
    "HomeLast5GoalsScored",
    "AwayLast5GoalsScored",
    "HomeLast5GoalsConceded",
    "AwayLast5GoalsConceded",
    "HomeElo",
    "AwayElo"
]

# Remove matches with missing values in these features.
model_df = df.dropna(subset=feature_columns).copy()

print("Clean dataset shape:", model_df.shape)
print("\nFeatures:")
print(feature_columns)


# ============================================================
# DEFINE INPUTS AND TARGETS
# ============================================================

X = model_df[feature_columns]

# Separate targets for home goals and away goals.
y_home = model_df["FTHG"]
y_away = model_df["FTAG"]

print("\nInput features shape:", X.shape)
print("Home goals target shape:", y_home.shape)
print("Away goals target shape:", y_away.shape)


# ============================================================
# SPLIT DATASET BY SEASON
# ============================================================

# Use the same chronological split as our original model.
train_mask = model_df["Season"] <= "2023-2024"
val_mask = model_df["Season"] == "2024-2025"
test_mask = model_df["Season"] == "2025-2026"

X_train = X.loc[train_mask]
X_val = X.loc[val_mask]
X_test = X.loc[test_mask]

y_home_train = y_home.loc[train_mask]
y_away_train = y_away.loc[train_mask]

y_val_results = model_df.loc[val_mask, "FTR"]

print("\nDataset split:")
print("Training matches:", len(X_train))
print("Validation matches:", len(X_val))
print("Testing matches:", len(X_test))


# ============================================================
# CREATE POISSON REGRESSION MODELS
# ============================================================

# Home goals model.
home_goals_model = Pipeline([
    ("scaler", StandardScaler()),
    ("poisson", PoissonRegressor(alpha=0.1, max_iter=1000))
])

# Away goals model.
away_goals_model = Pipeline([
    ("scaler", StandardScaler()),
    ("poisson", PoissonRegressor(alpha=0.1, max_iter=1000))
])


# ============================================================
# TRAIN BOTH MODELS
# ============================================================

home_goals_model.fit(X_train, y_home_train)
away_goals_model.fit(X_train, y_away_train)

print("\nBoth simplified Poisson models trained successfully!")


# ============================================================
# SAVE TRAINED MODELS
# ============================================================

model_dir = Path("ml/saved_models")
model_dir.mkdir(parents=True, exist_ok=True)

# Use separate filenames to protect our original models.
joblib.dump(
    home_goals_model,
    model_dir / "home_poisson_simple.joblib"
)

joblib.dump(
    away_goals_model,
    model_dir / "away_poisson_simple.joblib"
)

joblib.dump(
    feature_columns,
    model_dir / "feature_columns_simple.joblib"
)

print("Simplified models and feature names saved successfully!")


# ============================================================
# PREDICT EXPECTED GOALS
# ============================================================

home_expected_goals = home_goals_model.predict(X_val)
away_expected_goals = away_goals_model.predict(X_val)

print("\nFirst 5 validation matches:")

for i in range(min(5, len(X_val))):
    match = model_df.loc[val_mask].iloc[i]

    print(f"\n{match['HomeTeam']} vs {match['AwayTeam']}")
    print(f"Predicted home goals: {home_expected_goals[i]:.2f}")
    print(f"Predicted away goals: {away_expected_goals[i]:.2f}")
    print(f"Actual score: {match['FTHG']}-{match['FTAG']}")


# ============================================================
# TEST MATCH RESULT PROBABILITIES
# ============================================================

print("\nFirst 5 Poisson match result predictions:")

for i in range(min(5, len(X_val))):
    home_prob, draw_prob, away_prob = calculate_match_probabilities(
        home_expected_goals[i],
        away_expected_goals[i]
    )

    match = model_df.loc[val_mask].iloc[i]

    print(f"\n{match['HomeTeam']} vs {match['AwayTeam']}")
    print(f"Home win: {home_prob:.2%}")
    print(f"Draw: {draw_prob:.2%}")
    print(f"Away win: {away_prob:.2%}")
    print(f"Actual result: {match['FTR']}")


# ============================================================
# EVALUATE POISSON MODEL
# ============================================================

# Store predicted probabilities in A, D, H order.
all_probabilities = []

for home_lambda, away_lambda in zip(
    home_expected_goals,
    away_expected_goals
):
    home_prob, draw_prob, away_prob = calculate_match_probabilities(
        home_lambda,
        away_lambda
    )

    all_probabilities.append([away_prob, draw_prob, home_prob])

val_probabilities = np.array(all_probabilities)

classes = np.array(["A", "D", "H"])

# Select the outcome with the highest probability.
predicted_results = classes[
    np.argmax(val_probabilities, axis=1)
]

actual_results = y_val_results.to_numpy()

accuracy = accuracy_score(actual_results, predicted_results)

print("\nSimplified Poisson validation results:")
print(f"Accuracy: {accuracy:.2%}")


# ============================================================
# CALCULATE MULTICLASS BRIER SCORE
# ============================================================

# One-hot encode actual results.
# A -> [1, 0, 0]
# D -> [0, 1, 0]
# H -> [0, 0, 1]

actual_one_hot = (
    actual_results[:, None] == classes[None, :]
).astype(int)

squared_errors = (val_probabilities - actual_one_hot) ** 2

brier_score = np.sum(squared_errors, axis=1).mean()

print(f"Brier score: {brier_score:.4f}")


# ============================================================
# CONFUSION MATRIX
# ============================================================

matrix = confusion_matrix(
    actual_results,
    predicted_results,
    labels=classes
)

print("\nConfusion matrix:")

print(pd.DataFrame(
    matrix,
    index=["Actual A", "Actual D", "Actual H"],
    columns=["Predicted A", "Predicted D", "Predicted H"]
))


# ============================================================
# ANALYZE DRAW PROBABILITIES
# ============================================================

draw_probabilities = val_probabilities[:, 1]

print("\nDraw probability analysis:")
print(f"Average draw probability: {draw_probabilities.mean():.2%}")
print(f"Highest draw probability: {draw_probabilities.max():.2%}")

print(
    "Average probability for actual draws:",
    f"{draw_probabilities[actual_results == 'D'].mean():.2%}"
)

print(
    "Average probability for non-draws:",
    f"{draw_probabilities[actual_results != 'D'].mean():.2%}"
)

print(
    "Matches predicted as draws:",
    np.sum(predicted_results == "D")
)


# ============================================================
# EXPERIMENT WITH DIFFERENT REGULARIZATION STRENGTHS
# ============================================================

alpha_values = [0.01, 0.1, 1.0, 10.0]

print("\nPoisson regularization experiment:")

for alpha in alpha_values:

    home_model = Pipeline([
        ("scaler", StandardScaler()),
        ("poisson", PoissonRegressor(alpha=alpha, max_iter=1000))
    ])

    away_model = Pipeline([
        ("scaler", StandardScaler()),
        ("poisson", PoissonRegressor(alpha=alpha, max_iter=1000))
    ])

    home_model.fit(X_train, y_home_train)
    away_model.fit(X_train, y_away_train)

    home_goals = home_model.predict(X_val)
    away_goals = away_model.predict(X_val)

    probabilities = []

    for home_lambda, away_lambda in zip(
        home_goals,
        away_goals
    ):
        home_prob, draw_prob, away_prob = calculate_match_probabilities(
            home_lambda,
            away_lambda
        )

        probabilities.append([away_prob, draw_prob, home_prob])

    probabilities = np.array(probabilities)

    predictions = classes[np.argmax(probabilities, axis=1)]

    experiment_accuracy = accuracy_score(
        actual_results,
        predictions
    )

    squared_errors = (probabilities - actual_one_hot) ** 2
    experiment_brier = np.sum(squared_errors, axis=1).mean()

    print(
        f"Alpha: {alpha:<5} | "
        f"Accuracy: {experiment_accuracy:.2%} | "
        f"Brier score: {experiment_brier:.4f}"
    )
