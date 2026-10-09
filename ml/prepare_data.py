import pandas as pd


# ============================================================
# HELPER FUNCTIONS


# ============================================================
def get_points(match, team):
    # Return the number of league points earned by a team
    # in a single match.
    # If the team was playing at home:
    if team == match["HomeTeam"]:
        if match["FTR"] == "H":
            return 3
        elif match["FTR"] == "D":
            return 1
        else:
            return 0
    # If the team was playing away:
    elif team == match["AwayTeam"]:
        if match["FTR"] == "A":
            return 3
        elif match["FTR"] == "D":
            return 1
        else:
            return 0


def get_goals_scored(match, team):
    # Return the number of goals scored by a team
    # in a single match.
    # If the team was the home team, its goals are stored
    # in FTHG (Full Time Home Goals).
    if team == match["HomeTeam"]:
        return match["FTHG"]
    # Otherwise, the team was the away team, so its goals
    # are stored in FTAG (Full Time Away Goals).
    else:
        return match["FTAG"]


def get_goals_conceded(match, team):
    # Return the number of goals conceded by a team
    # in a single match.
    # If the team was the home team, the goals it conceded
    # are the goals scored by the away team.
    if team == match["HomeTeam"]:
        return match["FTAG"]
    # Otherwise, the team was the away team, so the goals
    # it conceded are the goals scored by the home team.
    else:
        return match["FTHG"]


def get_shots(match, team):
    if team == match["HomeTeam"]:
        return match["HS"]
    else:
        return match["AS"]


def get_shots_on_target(match, team):
    if team == match["HomeTeam"]:
        return match["HST"]
    else:
        return match["AST"]

# ============================================================
# ELO RATING HELPER FUNCTIONS
# ============================================================

def calculate_expected_score(rating_a, rating_b):
    # Calculate Team A's expected score based on
    # the difference between the two teams' Elo ratings.
    #
    # A higher rating means a higher expected score.
    #
    # If both teams have equal ratings, the expected
    # score for each team is 0.5.
    #
    # This value is NOT directly the probability of winning,
    # because Elo also accounts for draws.
    expected_score = 1 / (1 + 10 ** ((rating_b - rating_a) / 400))

    return expected_score

def update_elo_ratings(home_elo, away_elo, result, k=20):
    # Calculate the expected score for each team
    # using their Elo ratings before the match.
    home_expected = calculate_expected_score(home_elo, away_elo)
    away_expected = calculate_expected_score(away_elo, home_elo)

    # Convert the actual match result into Elo scores.
    #
    # Win = 1 point
    # Draw = 0.5 points
    # Loss = 0 points
    if result == "H":
        home_score = 1
        away_score = 0
    elif result == "A":
        home_score = 0
        away_score = 1
    elif result == "D":
        home_score = 0.5
        away_score = 0.5
    else:
        raise ValueError(f"Invalid match result: {result}")

    # Update both teams' ratings using the Elo formula.
    #
    # k=20 determines how strongly each match
    # affects the teams' ratings.
    new_home_elo = home_elo + k * (home_score - home_expected)
    new_away_elo = away_elo + k * (away_score - away_expected)

    # Return both updated ratings.
    return new_home_elo, new_away_elo

# ============================================================
# RECENT-FORM FUNCTIONS
# ============================================================
def get_last_5_points(df, team, current_date):
    # Find all matches involving this team that happened
    # BEFORE the match we are currently creating features for.
    #
    # The team could have played as either the home team
    # or the away team.
    previous_matches = df[
        ((df["HomeTeam"] == team) | (df["AwayTeam"] == team))
        & (df["Date"] < current_date)
    ]
    # The DataFrame is already sorted from oldest to newest.
    # Therefore, tail(5) gives us the team's 5 most recent
    # matches before the current match.
    last_five = previous_matches.tail(5)
    # A team needs 5 previous matches for us to calculate
    # a complete last-5 form score.
    #
    # This mainly affects matches near the beginning of our
    # dataset where we do not yet have enough historical data.
    if len(last_five) < 5:
        return None
    # Start the team's form score at 0.
    points = 0
    # iterrows() gives us the index and the row for each match.
    # We do not need the index, so "_" is used to ignore it.
    for _, match in last_five.iterrows():
        # get_points() returns:
        # 3 for a win
        # 1 for a draw
        # 0 for a loss
        #
        # Add the points from this match to the team's total.
        points += get_points(match, team)
    # Return the total points earned across the previous
    # 5 Premier League matches.
    #
    # The result will be between 0 and 15.
    return points


def get_last_5_home_points(df, team, current_date):
    # Find matches before the current match where this team
    # specifically played at home.
    previous_home_matches = df[
        (df["HomeTeam"] == team)
        & (df["Date"] < current_date)
    ]
    # Take the team's 5 most recent home matches.
    last_five_home = previous_home_matches.tail(5)
    # If we do not have 5 previous home matches,
    # we cannot calculate a complete home-form score.
    if len(last_five_home) < 5:
        return None
    # Start the total at 0.
    points = 0
    # Add the league points earned in each of those
    # 5 home matches.
    for _, match in last_five_home.iterrows():
        points += get_points(match, team)
    # Return the total points earned across the team's
    # previous 5 home Premier League matches.
    return points


def get_last_5_away_points(df, team, current_date):
    # Find matches before the current match where this team
    # specifically played away.
    previous_away_matches = df[
        (df["AwayTeam"] == team)
        & (df["Date"] < current_date)
    ]
    # Take the team's 5 most recent away matches.
    last_five_away = previous_away_matches.tail(5)
    # If we do not have 5 previous away matches,
    # we cannot calculate a complete away-form score.
    if len(last_five_away) < 5:
        return None
    # Start the total at 0.
    points = 0
    # Add the league points earned in each of those
    # 5 away matches.
    for _, match in last_five_away.iterrows():
        points += get_points(match, team)
    # Return the total points earned across the team's
    # previous 5 away Premier League matches.
    return points


def get_last_5_goals(df, team, current_date):
    # Find all matches involving this team that happened
    # BEFORE the match we are currently creating features for.
    previous_matches = df[
        ((df["HomeTeam"] == team) | (df["AwayTeam"] == team))
        & (df["Date"] < current_date)
    ]
    # Take the team's 5 most recent Premier League matches.
    last_five = previous_matches.tail(5)
    # A team needs 5 previous matches for us to calculate
    # complete last-5 goal statistics.
    #
    # If there are fewer than 5, return two missing values:
    # one for goals scored and one for goals conceded.
    if len(last_five) < 5:
        return None, None
    # Start both totals at 0.
    goals_scored = 0
    goals_conceded = 0
    # Go through each of the team's previous 5 matches.
    for _, match in last_five.iterrows():
        # Add the goals this team scored in the match.
        goals_scored += get_goals_scored(match, team)
        # Add the goals this team conceded in the match.
        goals_conceded += get_goals_conceded(match, team)
    # Return both values.
    #
    # Because two values are returned, we can later store them
    # in two variables at the same time:
    #
    # goals_scored, goals_conceded = get_last_5_goals(...)
    return goals_scored, goals_conceded


def get_last_5_avg_shots(df, team, current_date):
    # Find all matches involving this team that happened
    # BEFORE the match we are currently creating features for.
    #
    # The team could have played as either the home team
    # or the away team.
    previous_matches = df[
        ((df["HomeTeam"] == team) | (df["AwayTeam"] == team))
        & (df["Date"] < current_date)
    ]
    # The DataFrame is already sorted from oldest to newest.
    # Therefore, tail(5) gives us the team's 5 most recent
    # matches before the current match.
    last_five = previous_matches.tail(5)
    # A team needs 5 previous matches for us to calculate
    # a complete last-5 average.
    #
    # If fewer than 5 matches are available, return None.
    if len(last_five) < 5:
        return None
    # Start the total number of shots at 0.
    total_shots = 0
    # Go through each of the team's previous 5 matches.
    for _, match in last_five.iterrows():
        # get_shots() returns the number of shots attempted
        # by the specified team in this match.
        #
        # It automatically checks whether the team was
        # playing at home or away.
        total_shots += get_shots(match, team)
    # Divide the total shots by 5 to calculate
    # the average number of shots per match.
    #
    # Example:
    # 10 + 15 + 12 + 18 + 20 = 75
    # 75 / 5 = 15 shots per match.
    return total_shots / 5


def get_last_5_avg_shots_on_target(df, team, current_date):
    # Find all matches involving this team that happened
    # BEFORE the match we are currently creating features for.
    #
    # The team could have played as either the home team
    # or the away team.
    previous_matches = df[
        ((df["HomeTeam"] == team) | (df["AwayTeam"] == team))
        & (df["Date"] < current_date)
    ]
    # The DataFrame is already sorted from oldest to newest.
    # Therefore, tail(5) gives us the team's 5 most recent
    # matches before the current match.
    last_five = previous_matches.tail(5)
    # A team needs 5 previous matches for us to calculate
    # a complete last-5 average.
    #
    # If fewer than 5 matches are available, return None.
    if len(last_five) < 5:
        return None
    # Start the total number of shots on target at 0.
    total_shots_on_target = 0
    # Go through each of the team's previous 5 matches.
    for _, match in last_five.iterrows():
        # get_shots_on_target() returns the number of shots
        # on target recorded by the specified team.
        #
        # It automatically checks whether the team was
        # playing at home or away.
        total_shots_on_target += get_shots_on_target(match, team)
    # Divide the total shots on target by 5 to calculate
    # the average number of shots on target per match.
    #
    # Example:
    # 4 + 6 + 3 + 7 + 5 = 25
    # 25 / 5 = 5 shots on target per match.
    return total_shots_on_target / 5


# ============================================================
# LOAD HISTORICAL PREMIER LEAGUE DATA


# ============================================================
# Columns we need from the original Football-Data CSV files.
columns = [
    "Date",
    "HomeTeam",
    "AwayTeam",
    "FTHG",
    "FTAG",
    "FTR",
    "HS",
    "AS",
    "HST",
    "AST"
]
# Premier League seasons included in our historical dataset.
seasons = [
    "2015-2016",
    "2016-2017",
    "2017-2018",
    "2018-2019",
    "2019-2020",
    "2020-2021",
    "2021-2022",
    "2022-2023",
    "2023-2024",
    "2024-2025",
    "2025-2026"
]
# This list will temporarily store the DataFrame
# for each individual season.
all_seasons = []
# Load and clean each season one at a time.
for season in seasons:
    # Build the path to this season's CSV file.
    file_path = f"data/raw/{season}.csv"
    # Read the CSV into a pandas DataFrame.
    df = pd.read_csv(file_path)
    # Keep only the columns our project needs.
    df = df[columns]
    # Add the season so that every match still records
    # which Premier League season it belongs to.
    df["Season"] = season
    # Store this season's DataFrame in our list.
    all_seasons.append(df)


# ============================================================
# COMBINE AND ORGANIZE THE DATA


# ============================================================
# Combine all 11 seasons into one DataFrame.
df = pd.concat(all_seasons, ignore_index=True)
# Convert the Date column from text into actual pandas
# datetime values so dates can be compared correctly.
df["Date"] = pd.to_datetime(
    df["Date"],
    format="mixed",
    dayfirst=True
)
# Sort every match from oldest to newest.
#
# This is important because our feature calculations depend
# on knowing which matches happened before the current match.
df = df.sort_values("Date").reset_index(drop=True)


# ============================================================
# CREATE STORAGE FOR OUR NEW FEATURES


# ============================================================
# These lists will store general recent-form points.
home_last_5_points = []
away_last_5_points = []
# These lists will store venue-specific recent-form points.
home_last_5_home_points = []
away_last_5_away_points = []
# These lists will store goals scored across the previous
# 5 Premier League matches.
home_last_5_goals_scored = []
away_last_5_goals_scored = []
# These lists will store goals conceded across the previous
# 5 Premier League matches.
home_last_5_goals_conceded = []
away_last_5_goals_conceded = []
# Lists to store average shots across the previous 5 matches.
home_last_5_avg_shots = []
away_last_5_avg_shots = []
# Lists to store average shots on target across the previous 5 matches.
home_last_5_avg_shots_on_target = []
away_last_5_avg_shots_on_target = []


# ============================================================
# CALCULATE FEATURES FOR EVERY MATCH


# ============================================================
# Go through every match in chronological order.
#
# For each row, "match" represents the current match for which
# we are creating pre-match features.
for _, match in df.iterrows():

    # --------------------------------------------------------
    # GENERAL RECENT FORM

    # --------------------------------------------------------
    # Calculate how many league points the home team earned
    # across its previous 5 Premier League matches.
    home_points = get_last_5_points(
        df,
        match["HomeTeam"],
        match["Date"]
    )
    # Calculate how many league points the away team earned
    # across its previous 5 Premier League matches.
    away_points = get_last_5_points(
        df,
        match["AwayTeam"],
        match["Date"]
    )

    # --------------------------------------------------------
    # HOME/AWAY-SPECIFIC FORM

    # --------------------------------------------------------
    # Calculate how many league points the home team earned
    # across its previous 5 HOME Premier League matches.
    home_home_points = get_last_5_home_points(
        df,
        match["HomeTeam"],
        match["Date"]
    )
    # Calculate how many league points the away team earned
    # across its previous 5 AWAY Premier League matches.
    away_away_points = get_last_5_away_points(
        df,
        match["AwayTeam"],
        match["Date"]
    )

    # --------------------------------------------------------
    # RECENT GOALS SCORED AND CONCEDED

    # --------------------------------------------------------
    # Calculate how many goals the home team scored and
    # conceded across its previous 5 Premier League matches.
    #
    # get_last_5_goals() returns two values, so Python stores
    # the first in home_goals_scored and the second in
    # home_goals_conceded.
    home_goals_scored, home_goals_conceded = get_last_5_goals(
        df,
        match["HomeTeam"],
        match["Date"]
    )
    # Do the same thing for the away team.
    away_goals_scored, away_goals_conceded = get_last_5_goals(
        df,
        match["AwayTeam"],
        match["Date"]
    )

    # --------------------------------------------------------
    # RECENT SHOTS AND SHOTS ON TARGET

    # --------------------------------------------------------
    # Calculate the average number of shots attempted
    # by each team in its previous 5 matches.
    home_avg_shots = get_last_5_avg_shots(
        df, match["HomeTeam"], match["Date"]
    )
    away_avg_shots = get_last_5_avg_shots(
        df, match["AwayTeam"], match["Date"]
    )
    # Calculate the average number of shots on target
    # recorded by each team in its previous 5 matches.
    home_avg_shots_on_target = get_last_5_avg_shots_on_target(
        df, match["HomeTeam"], match["Date"]
    )
    away_avg_shots_on_target = get_last_5_avg_shots_on_target(
        df, match["AwayTeam"], match["Date"]
    )

    # --------------------------------------------------------
    # STORE THE RESULTS

    # --------------------------------------------------------
    # Store the general recent-form values.
    home_last_5_points.append(home_points)
    away_last_5_points.append(away_points)
    # Store the venue-specific recent-form values.
    home_last_5_home_points.append(home_home_points)
    away_last_5_away_points.append(away_away_points)
    # Store the recent goal-scoring values.
    home_last_5_goals_scored.append(home_goals_scored)
    away_last_5_goals_scored.append(away_goals_scored)
    # Store the recent goals-conceded values.
    home_last_5_goals_conceded.append(home_goals_conceded)
    away_last_5_goals_conceded.append(away_goals_conceded)
    # Store the average shots attempted by each team.
    home_last_5_avg_shots.append(home_avg_shots)
    away_last_5_avg_shots.append(away_avg_shots)
    # Store the average shots on target for each team.
    home_last_5_avg_shots_on_target.append(home_avg_shots_on_target)
    away_last_5_avg_shots_on_target.append(away_avg_shots_on_target)


# ============================================================
# ADD FEATURES TO THE DATAFRAME


# ============================================================
# General recent form.
df["HomeLast5Points"] = home_last_5_points
df["AwayLast5Points"] = away_last_5_points
# Home/away-specific recent form.
df["HomeLast5HomePoints"] = home_last_5_home_points
df["AwayLast5AwayPoints"] = away_last_5_away_points
# Recent attacking form.
df["HomeLast5GoalsScored"] = home_last_5_goals_scored
df["AwayLast5GoalsScored"] = away_last_5_goals_scored
# Recent defensive form.
df["HomeLast5GoalsConceded"] = home_last_5_goals_conceded
df["AwayLast5GoalsConceded"] = away_last_5_goals_conceded
# Average shots attempted across the previous 5 matches.
df["HomeLast5AvgShots"] = home_last_5_avg_shots
df["AwayLast5AvgShots"] = away_last_5_avg_shots
# Average shots on target across the previous 5 matches.
df["HomeLast5AvgShotsOnTarget"] = home_last_5_avg_shots_on_target
df["AwayLast5AvgShotsOnTarget"] = away_last_5_avg_shots_on_target

# ============================================================
# CALCULATE HISTORICAL ELO RATINGS
# ============================================================

def calculate_elo_features(df):
    # Store each team's current Elo rating in a dictionary.
    #
    # Example:
    # {"Arsenal": 1500, "Chelsea": 1500}
    #
    # Teams not yet encountered will start with 1500 Elo.
    team_ratings = {}

    # Store the pre-match Elo ratings for each match.
    home_elo_values = []
    away_elo_values = []

    # Process matches in chronological order.
    #
    # Each match must use the ratings available BEFORE
    # that match takes place.
    for match in df.itertuples(index=False):
        home_team = match.HomeTeam
        away_team = match.AwayTeam
        result = match.FTR

        # Get both teams' current ratings.
        #
        # .get(team, 1500) returns 1500 if the team
        # does not already exist in the dictionary.
        home_elo = team_ratings.get(home_team, 1500)
        away_elo = team_ratings.get(away_team, 1500)

        # Save the ratings BEFORE updating them.
        #
        # These are the values our machine learning
        # model will eventually use for predictions.
        home_elo_values.append(home_elo)
        away_elo_values.append(away_elo)

        # Calculate updated ratings using the result
        # of the match that just finished.
        new_home_elo, new_away_elo = update_elo_ratings(
            home_elo, away_elo, result
        )

        # Save the updated ratings so they're available
        # when these teams play their next matches.
        team_ratings[home_team] = new_home_elo
        team_ratings[away_team] = new_away_elo

    # Add the pre-match Elo ratings as new columns.
    df["HomeElo"] = home_elo_values
    df["AwayElo"] = away_elo_values

    return df

# ============================================================
# ADD ELO RATINGS TO OUR DATASET
# ============================================================

# Calculate pre-match Elo ratings for all historical matches.
df = calculate_elo_features(df)

# ============================================================
# SAVE THE PROCESSED DATASET


# ============================================================
# Save the cleaned and feature-engineered dataset.
#
# index=False prevents pandas from adding its own row-number
# column to the CSV.
df.to_csv(
    "data/processed/premier_league_matches.csv",
    index=False
)
print("Dataset shape:", df.shape)
print("\nColumns:")
print(df.columns.tolist())
print("\nMissing values:")
print(df.isnull().sum())
print("\nRows with missing features:")
print(df[df["HomeLast5Points"].isna()][
    ["Date", "HomeTeam", "AwayTeam", "Season"]
].head(15))


# ============================================================
# PREPARE DATASET FOR MACHINE LEARNING
# ============================================================

# Identify the columns containing our 14 engineered features.
feature_columns = df.columns[11:]

# Remove matches with missing values in any feature.
# Keep the original DataFrame unchanged.
model_df = df.dropna(subset=feature_columns).copy()

# Display how many matches are available for training.
print("Matches available for modeling:", len(model_df))

# Display how many matches were excluded.
print("Matches excluded:", len(df) - len(model_df))

# Test Elo expected score calculations.
print("\nElo test:")
print("Equal teams:", calculate_expected_score(1500, 1500))
print("Stronger team:", calculate_expected_score(1700, 1600))
print("Weaker team:", calculate_expected_score(1600, 1700))

# ============================================================
# TEST ELO RATING UPDATES
# ============================================================

# Arsenal starts with 1700 Elo.
# Chelsea starts with 1600 Elo.
#
# Test how their ratings change depending on the result.
print("\nElo rating update tests:")

for result in ["H", "D", "A"]:
    new_home, new_away = update_elo_ratings(
        1700, 1600, result
    )

    print(
        f"Result {result}: "
        f"Arsenal = {new_home:.2f}, "
        f"Chelsea = {new_away:.2f}"
    )

# Display the first 10 matches with their Elo ratings.
print("\nFirst 10 Elo ratings:")
print(df[["Date", "HomeTeam", "AwayTeam", "HomeElo", "AwayElo"]].head(10))

# Check whether either Elo column contains missing values.
print("\nMissing Elo values:")
print(df[["HomeElo", "AwayElo"]].isna().sum())

# Display the updated dataset dimensions.
print("\nDataset shape with Elo:", df.shape)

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