import pandas as pd


def get_points(match, team):
    # Check if the team was the home team
    if team == match["HomeTeam"]:
        if match["FTR"] == "H":
            return 3
        elif match["FTR"] == "D":
            return 1
        else:
            return 0

    # Otherwise, check if the team was the away team
    elif team == match["AwayTeam"]:
        if match["FTR"] == "A":
            return 3
        elif match["FTR"] == "D":
            return 1
        else:
            return 0
















# Columns we need from the original Football-Data CSV files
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

# Premier League seasons included in our historical dataset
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

# Store each season's DataFrame before combining them
all_seasons = []

# Load and clean each season
for season in seasons:
    file_path = f"data/raw/{season}.csv"

    # Read the season's CSV into a DataFrame
    df = pd.read_csv(file_path)

    # Keep only the columns our project needs
    df = df[columns]

    # Record which season each match belongs to
    df["Season"] = season

    # Save this season's DataFrame to our list
    all_seasons.append(df)

# Combine all 11 seasons into one DataFrame
df = pd.concat(all_seasons, ignore_index=True)

# Convert Date from text into a pandas datetime
df["Date"] = pd.to_datetime(df["Date"], format="mixed", dayfirst=True)

# Sort all matches from oldest to newest and reset index
df = df.sort_values("Date").reset_index(drop=True)

# Save the cleaned dataset
df.to_csv("data/processed/premier_league_matches.csv", index=False)
