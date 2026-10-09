import pandas as pd
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline
from sklearn.metrics import accuracy_score
from sklearn.metrics import confusion_matrix, classification_report


# ============================================================
# LOAD THE PROCESSED PREMIER LEAGUE DATASET
# ============================================================

# Load the historical dataset created by prepare_data.py.
#
# This dataset contains the original match information
# along with the 12 features we engineered.
file_path = "data/processed/premier_league_matches.csv"

df = pd.read_csv(file_path)

# Display the total number of matches and columns.
print("Original dataset shape:", df.shape)


# ============================================================
# REMOVE MATCHES WITH INCOMPLETE FEATURES
# ============================================================

# Identify the 12 columns containing our engineered features.
#
# These begin at column index 11 because the first 11 columns
# contain the original match information and season.
feature_columns = df.columns[11:].tolist()

# Remove matches where at least one feature is missing.
#
# These are generally matches where a team did not have
# enough previous matches to calculate its recent form.
#
# .copy() creates a separate DataFrame without modifying
# our original processed dataset.
df = df.dropna(subset=feature_columns).copy()

# Display how many matches remain available for modeling.
print("Clean dataset shape:", df.shape)

# Display the names of our 12 input features.
print("\nFeatures:")
print(feature_columns)

# ============================================================
# SEPARATE INPUT FEATURES AND TARGET
# ============================================================

# X contains the 12 historical performance features
# that our model will use to predict match outcomes.
#
# Each row represents one Premier League match.
# Each column represents one pre-match statistic.
X = df[feature_columns]

# y contains the actual result of each match.
#
# FTR stands for Full Time Result:
# H = Home team won
# D = Draw
# A = Away team won
#
# These are the correct answers the model will learn from.
y = df["FTR"]

# Display the dimensions of our inputs and targets.
print("\nInput features shape:", X.shape)
print("Target shape:", y.shape)

# Display how many matches ended in each result.
print("\nMatch result distribution:")
print(y.value_counts())

# ============================================================
# SPLIT DATA INTO TRAINING, VALIDATION, AND TESTING SETS
# ============================================================

# Use the older seasons to train our machine learning model.
#
# The model will learn relationships between historical
# team performance and actual match outcomes.
train_df = df[df["Season"] <= "2023-2024"].copy()

# Use the 2024-2025 season for validation.
#
# This allows us to evaluate and improve our model
# without using the final test season.
val_df = df[df["Season"] == "2024-2025"].copy()

# Reserve the 2025-2026 season for final testing.
#
# We will avoid using these results to make decisions
# while developing our model.
test_df = df[df["Season"] == "2025-2026"].copy()

# Separate the input features and target for each dataset.
X_train = train_df[feature_columns]
y_train = train_df["FTR"]

X_val = val_df[feature_columns]
y_val = val_df["FTR"]

X_test = test_df[feature_columns]
y_test = test_df["FTR"]

# Display the number of matches in each dataset.
print("\nDataset split:")
print("Training matches:", len(X_train))
print("Validation matches:", len(X_val))
print("Testing matches:", len(X_test))

# Verify that all matches were assigned to a dataset.
print("Total matches assigned:", len(X_train) + len(X_val) + len(X_test))


# ============================================================
# CREATE AND TRAIN OUR FIRST MACHINE LEARNING MODEL
# ============================================================

# Create a machine learning pipeline.
#
# A pipeline combines multiple processing steps into
# one object that can be trained and used for predictions.
model = Pipeline([
    # StandardScaler adjusts our numerical features
    # so they have comparable scales.
    #
    # It learns the mean and standard deviation
    # from the training data only.
    ("scaler", StandardScaler()),

    # LogisticRegression learns the relationship between
    # our 12 features and the three possible outcomes:
    # Home win, Draw, or Away win.
    #
    # With three target classes, scikit-learn uses
    # multinomial logistic regression.
    ("classifier", LogisticRegression(max_iter=1000))
])

# Train the model using historical match statistics
# and their actual results.
#
# The model learns patterns from the training seasons only.
model.fit(X_train, y_train)

print("\nModel training completed successfully!")


# ============================================================
# EVALUATE THE MODEL ON VALIDATION DATA
# ============================================================

# Ask the trained model to predict the result
# of every match in the validation season.
#
# The output contains H, D, or A for each match.
val_predictions = model.predict(X_val)

# Compare the predicted results against the actual results.
#
# Accuracy measures the percentage of matches
# where the model predicted the correct outcome.
val_accuracy = accuracy_score(y_val, val_predictions)

print("\nValidation results:")
print(f"Model accuracy: {val_accuracy:.2%}")

# Calculate the accuracy of a simple baseline
# that always predicts a home win.
#
# This gives us something to compare our model against.
baseline_predictions = ["H"] * len(y_val)
baseline_accuracy = accuracy_score(y_val, baseline_predictions)

print(f"Always-home-win baseline: {baseline_accuracy:.2%}")

import numpy as np


# ============================================================
# EVALUATE PREDICTED PROBABILITIES
# ============================================================

# Predict the probability of each possible outcome
# for every match in the validation dataset.
#
# Each row contains three probabilities that add up to 1.
val_probabilities = model.predict_proba(X_val)

# Get the order of the outcome classes.
#
# scikit-learn uses alphabetical order:
# A = Away win, D = Draw, H = Home win.
classes = model.classes_

print("\nProbability class order:", classes)

# Display probabilities for the first five matches.
print("\nFirst 5 validation predictions:")

for i in range(5):
    print(f"\nMatch {i + 1}:")
    print("Actual result:", y_val.iloc[i])

    for outcome, probability in zip(classes, val_probabilities[i]):
        print(f"{outcome}: {probability:.2%}")


# ============================================================
# CALCULATE MULTICLASS BRIER SCORE
# ============================================================

# Convert the actual match results into one-hot vectors.
#
# Example:
# If the class order is [A, D, H], a home win becomes:
# [0, 0, 1]
#
# This allows us to compare the model's probabilities
# against what actually happened.
actual_results = (
    y_val.to_numpy()[:, None] == classes[None, :]
).astype(int)

# Calculate the squared difference between each
# predicted probability and the actual outcome.
squared_errors = (val_probabilities - actual_results) ** 2

# Sum the three squared errors for each match,
# then calculate the average across all matches.
#
# Lower Brier scores indicate better predictions.
# A perfect model would have a Brier score of 0.
brier_score = np.mean(np.sum(squared_errors, axis=1))

print(f"\nValidation Brier score: {brier_score:.4f}")

# ============================================================
# COMPARE MODEL AGAINST A PROBABILISTIC BASELINE
# ============================================================

# Calculate the historical probability of each outcome
# using only the training dataset.
#
# normalize=True converts outcome counts into proportions.
# For example, 0.45 represents a 45% probability.
historical_probabilities = y_train.value_counts(normalize=True)

# Arrange the probabilities in the same class order
# used by our model: A, D, H.
#
# This ensures each predicted probability is compared
# against the correct actual outcome.
baseline_probs = historical_probabilities.reindex(classes).to_numpy()

# The baseline predicts the same three probabilities
# for every match in the validation season.
#
# np.tile repeats our probability array once per match.
baseline_probabilities = np.tile(baseline_probs, (len(y_val), 1))

# Calculate the baseline's multiclass Brier score
# using the same actual results as our model.
baseline_squared_errors = (baseline_probabilities - actual_results) ** 2
baseline_brier = np.mean(np.sum(baseline_squared_errors, axis=1))

# Compare the two probability forecasting approaches.
print("\nProbability baseline comparison:")
print("Historical outcome probabilities:")

for outcome, probability in zip(classes, baseline_probs):
    print(f"{outcome}: {probability:.2%}")

print(f"\nModel Brier score: {brier_score:.4f}")
print(f"Baseline Brier score: {baseline_brier:.4f}")

# A positive improvement means our model produces
# better probability predictions than the baseline.
improvement = baseline_brier - brier_score

print(f"Brier score improvement: {improvement:.4f}")

# ============================================================
# ANALYZE MODEL PREDICTIONS BY MATCH OUTCOME
# ============================================================

# A confusion matrix compares actual match results
# against the results predicted by our model.
#
# Rows represent actual outcomes.
# Columns represent predicted outcomes.
#
# The diagonal contains correct predictions.
matrix = confusion_matrix(y_val, val_predictions, labels=classes)

# Convert the matrix into a labeled DataFrame
# so the results are easier to understand.
confusion_df = pd.DataFrame(
    matrix,
    index=[f"Actual {c}" for c in classes],
    columns=[f"Predicted {c}" for c in classes]
)

print("\nConfusion matrix:")
print(confusion_df)

# Generate a detailed classification report.
#
# Precision measures how often a predicted outcome is correct.
# Recall measures how often the model identifies an actual outcome.
# F1-score combines precision and recall.
print("\nClassification report:")
print(classification_report(
    y_val,
    val_predictions,
    labels=classes,
    zero_division=0
))

# ============================================================
# ANALYZE DRAW PROBABILITIES
# ============================================================

# Find the position of the draw class in the model's
# probability output.
#
# Our current class order is A, D, H, so D is index 1.
# Using list.index() avoids hardcoding that position.
draw_index = list(classes).index("D")

# Extract the predicted draw probability for every
# match in our validation dataset.
draw_probabilities = val_probabilities[:, draw_index]

# Identify matches that actually ended in draws.
actual_draws = y_val.to_numpy() == "D"

# Compare draw probabilities for matches that ended
# in draws versus matches that did not.
print("\nDraw probability analysis:")
print(f"Average draw probability: {draw_probabilities.mean():.2%}")
print(f"Highest draw probability: {draw_probabilities.max():.2%}")

print(
    f"Average probability for actual draws: "
    f"{draw_probabilities[actual_draws].mean():.2%}"
)

print(
    f"Average probability for non-draws: "
    f"{draw_probabilities[~actual_draws].mean():.2%}"
)

# Count how many matches received a draw probability
# of at least 30%.
high_draw_probability = (draw_probabilities >= 0.30).sum()

print(f"Matches with draw probability >= 30%: {high_draw_probability}")

# ============================================================
# ANALYZE BRIER SCORE BY MATCH OUTCOME
# ============================================================

# Calculate the average squared probability error
# for each outcome separately.
#
# This helps us understand whether our model is better
# at estimating home wins, draws, or away wins.
#
# The three values add up to our multiclass Brier score.
print("\nBrier score breakdown by outcome:")

for i, outcome in enumerate(classes):
    # Compare the predicted probability for this outcome
    # against whether it actually happened (1 or 0).
    outcome_errors = (
        val_probabilities[:, i] - actual_results[:, i]
    ) ** 2

    # Calculate the average squared error across all matches.
    outcome_brier = outcome_errors.mean()

    print(f"{outcome}: {outcome_brier:.4f}")