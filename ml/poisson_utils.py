import numpy as np
from scipy.stats import poisson


def calculate_match_probabilities(home_lambda, away_lambda):
    max_goals = 10

    goals = np.arange(max_goals + 1)

    home_goal_probs = poisson.pmf(goals, home_lambda)
    away_goal_probs = poisson.pmf(goals, away_lambda)

    score_probabilities = np.outer(
        home_goal_probs,
        away_goal_probs
    )

    home_win_prob = np.tril(score_probabilities, k=-1).sum()
    draw_prob = np.trace(score_probabilities)
    away_win_prob = np.triu(score_probabilities, k=1).sum()

    total = home_win_prob + draw_prob + away_win_prob

    return (
        home_win_prob / total,
        draw_prob / total,
        away_win_prob / total
    )