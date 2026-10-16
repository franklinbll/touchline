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

