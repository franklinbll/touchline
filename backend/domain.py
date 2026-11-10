"""Pure validation and scoring shared by HTTP workflows and tests."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

OUTCOMES = ("H", "D", "A")


class UserPrediction(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    home: float = Field(ge=0, le=100)
    draw: float = Field(ge=0, le=100)
    away: float = Field(ge=0, le=100)
    official_pick: Literal["H", "D", "A"] | None = None

    @model_validator(mode="after")
    def validate_probabilities(self):
        values = (self.home, self.draw, self.away)
        if abs(sum(values) - 100) > 0.000001:
            raise ValueError("Probabilities must total 100%")
        winners = [key for key, value in zip(OUTCOMES, values) if value == max(values)]
        if self.official_pick is None and len(winners) == 1:
            self.official_pick = winners[0]
        if self.official_pick not in winners:
            raise ValueError("Select an official winner from the highest-probability outcomes; ties require an explicit choice")
        return self


def outcome(home, away):
    return "H" if home > away else "A" if away > home else "D"


def brier(probabilities, actual):
    return sum((p - int(key == actual)) ** 2 for p, key in zip(probabilities, OUTCOMES))


def state_for(fixture, prediction, now):
    if prediction and prediction.get("revealed_at"):
        return "revealed" if prediction.get("official_pick") else "forfeited"
    if now >= fixture["lock_at"] or fixture["status"] not in ("TIMED", "SCHEDULED"):
        return "locked" if prediction and prediction.get("official_pick") else "missed"
    return "predicted" if prediction and prediction.get("official_pick") else "open"


def has_final_result(fixture):
    """Use the synchronized final status and scores, never elapsed kickoff time."""
    return (fixture['status'] == 'FINISHED'
            and fixture.get('home_goals') is not None
            and fixture.get('away_goals') is not None)
