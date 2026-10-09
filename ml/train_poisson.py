
# ============================================================
# IMPORT LIBRARIES
# ============================================================

import pandas as pd
import numpy as np

from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import accuracy_score, confusion_matrix



# ============================================================
# LOAD THE PROCESSED DATASET
# ============================================================

# Load the same dataset used by our logistic regression model.
df = pd.read_csv("data/processed/premier_league_matches.csv")

print("Original dataset shape:", df.shape)


# ============================================================
# SELECT FEATURES
# ============================================================

# Select our 14 engineered pre-match features.
# The first 11 columns contain the original match information.
feature_columns = df.columns[11:].tolist()

# Remove matches with missing feature values.
model_df = df.dropna(subset=feature_columns).copy()

print("Clean dataset shape:", model_df.shape)
print("\nFeatures:")
print(feature_columns)


# ============================================================
# DEFINE INPUTS AND TARGETS
# ============================================================

# X contains the information available before kickoff.
X = model_df[feature_columns]

# Unlike logistic regression, we now have two targets:
# the number of goals scored by the home and away teams.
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

# Training targets for each goal-prediction model.
y_home_train = y_home.loc[train_mask]
y_away_train = y_away.loc[train_mask]

# Actual results for validation, used later to evaluate
# our Home/Draw/Away probability predictions.
y_val_results = model_df.loc[val_mask, "FTR"]

print("\nDataset split:")
print("Training matches:", len(X_train))
print("Validation matches:", len(X_val))
print("Testing matches:", len(X_test))



# ============================================================
# CREATE POISSON REGRESSION MODELS
# ============================================================

# Create a model to predict home goals.
#
# StandardScaler puts our features on comparable scales.
# PoissonRegressor learns the relationship between our
# features and the expected number of goals scored.
home_goals_model = Pipeline([
    ("scaler", StandardScaler()),
    ("poisson", PoissonRegressor(alpha=0.1, max_iter=1000))
])

# Create a separate model to predict away goals.
away_goals_model = Pipeline([
    ("scaler", StandardScaler()),
    ("poisson", PoissonRegressor(alpha=0.1, max_iter=1000))
])


# ============================================================
# TRAIN BOTH MODELS
# ============================================================

# Train the home goals model using historical home goals.
home_goals_model.fit(X_train, y_home_train)

# Train the away goals model using historical away goals.
away_goals_model.fit(X_train, y_away_train)

print("\nBoth Poisson models trained successfully!")


# ============================================================
# PREDICT EXPECTED GOALS
# ============================================================

# Generate expected goals for matches in the validation season.
#
# These are predictions made using patterns learned from
# the training seasons, not the actual match results.
home_expected_goals = home_goals_model.predict(X_val)
away_expected_goals = away_goals_model.predict(X_val)

# Display the first five predictions alongside actual goals.
print("\nFirst 5 validation matches:")

for i in range(5):
    match = model_df.loc[val_mask].iloc[i]

    print(f"\n{match['HomeTeam']} vs {match['AwayTeam']}")
    print(f"Predicted home goals: {home_expected_goals[i]:.2f}")
    print(f"Predicted away goals: {away_expected_goals[i]:.2f}")
    print(f"Actual score: {match['FTHG']}-{match['FTAG']}")




# ============================================================
# CONVERT EXPECTED GOALS INTO MATCH RESULT PROBABILITIES
# ============================================================

def calculate_match_probabilities(home_lambda, away_lambda):
    # Consider scorelines from 0-0 through 10-10.
    # Higher scores are possible but extremely unlikely.
    max_goals = 10

    goals = np.arange(max_goals + 1)

    # Calculate the probability of each team scoring
    # exactly 0, 1, 2, ..., 10 goals.
    home_goal_probs = poisson.pmf(goals, home_lambda)
    away_goal_probs = poisson.pmf(goals, away_lambda)

    # Build a matrix of scoreline probabilities.
    #
    # Rows represent home goals.
    # Columns represent away goals.
    #
    # We assume the two goal counts are independent.
    score_probabilities = np.outer(
        home_goal_probs,
        away_goal_probs
    )

    # Below the diagonal: home goals > away goals.
    home_win_prob = np.tril(score_probabilities, k=-1).sum()

    # Diagonal: home goals == away goals.
    draw_prob = np.trace(score_probabilities)

    # Above the diagonal: away goals > home goals.
    away_win_prob = np.triu(score_probabilities, k=1).sum()

    # Normalize to account for the small amount of probability
    # excluded by limiting each team to 10 goals.
    total = home_win_prob + draw_prob + away_win_prob

    return (
        home_win_prob / total,
        draw_prob / total,
        away_win_prob / total
    )


# ============================================================
# TEST MATCH RESULT PROBABILITIES
# ============================================================

print("\nFirst 5 Poisson match result predictions:")

for i in range(5):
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

# Store the predicted probabilities for every validation match.
# Each row contains probabilities in this order: A, D, H.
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

# Convert our list into a NumPy array.
val_probabilities = np.array(all_probabilities)

# Define the class order to match our probability columns.
classes = np.array(["A", "D", "H"])

# Select the outcome with the highest probability.
predicted_results = classes[np.argmax(val_probabilities, axis=1)]

# Compare predictions against the actual match results.
actual_results = y_val_results.to_numpy()

accuracy = accuracy_score(actual_results, predicted_results)

print("\nPoisson validation results:")
print(f"Accuracy: {accuracy:.2%}")


# ============================================================
# CALCULATE MULTICLASS BRIER SCORE
# ============================================================

# Convert actual results into one-hot encoded values.
# Example: an actual home win becomes [0, 0, 1].
actual_one_hot = (
    actual_results[:, None] == classes[None, :]
).astype(int)

# Calculate squared errors for all three outcomes.
squared_errors = (val_probabilities - actual_one_hot) ** 2

# Sum errors per match, then average across all matches.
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

# Draw probabilities are in column 1 because our order is A, D, H.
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

# Test different alpha values to see which produces
# the best probability predictions on validation data.
alpha_values = [0.01, 0.1, 1.0, 10.0]

print("\nPoisson regularization experiment:")

for alpha in alpha_values:

    # Create a new home goals model using this alpha.
    home_model = Pipeline([
        ("scaler", StandardScaler()),
        ("poisson", PoissonRegressor(alpha=alpha, max_iter=1000))
    ])

    # Create a new away goals model using the same alpha.
    away_model = Pipeline([
        ("scaler", StandardScaler()),
        ("poisson", PoissonRegressor(alpha=alpha, max_iter=1000))
    ])

    # Train both models using training data only.
    home_model.fit(X_train, y_home_train)
    away_model.fit(X_train, y_away_train)

    # Predict expected goals for the validation matches.
    home_goals = home_model.predict(X_val)
    away_goals = away_model.predict(X_val)

    # Convert expected goals into Home/Draw/Away probabilities.
    probabilities = []

    for home_lambda, away_lambda in zip(home_goals, away_goals):
        home_prob, draw_prob, away_prob = calculate_match_probabilities(
            home_lambda,
            away_lambda
        )

        # Maintain the same class order: A, D, H.
        probabilities.append([away_prob, draw_prob, home_prob])

    probabilities = np.array(probabilities)

    # Calculate accuracy using the most likely outcome.
    predictions = classes[np.argmax(probabilities, axis=1)]
    accuracy = accuracy_score(actual_results, predictions)

    # Calculate the multiclass Brier score.
    squared_errors = (probabilities - actual_one_hot) ** 2
    brier = np.sum(squared_errors, axis=1).mean()

    print(
        f"Alpha: {alpha:<5} | "
        f"Accuracy: {accuracy:.2%} | "
        f"Brier score: {brier:.4f}"
    )

