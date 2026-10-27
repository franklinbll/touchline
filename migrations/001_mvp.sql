-- Additive MVP schema. No existing prediction values are changed.
CREATE TABLE public.fixtures (
    match_id bigint PRIMARY KEY CHECK (match_id > 0),
    home_team_id bigint NOT NULL, away_team_id bigint NOT NULL,
    home_team text NOT NULL, away_team text NOT NULL,
    kickoff_at timestamptz NOT NULL, lock_at timestamptz NOT NULL,
    season integer NOT NULL, matchweek integer NOT NULL CHECK (matchweek BETWEEN 1 AND 38),
    original_matchweek integer NOT NULL CHECK (original_matchweek BETWEEN 1 AND 38),
    status text NOT NULL CHECK (status IN ('SCHEDULED','TIMED','IN_PLAY','PAUSED','FINISHED','SUSPENDED','POSTPONED','CANCELLED','AWARDED')),
    home_goals integer CHECK (home_goals >= 0), away_goals integer CHECK (away_goals >= 0),
    synced_at timestamptz NOT NULL DEFAULT now(),
    CHECK (home_team_id <> away_team_id),
    CHECK ((home_goals IS NULL) = (away_goals IS NULL)),
    CHECK (status <> 'FINISHED' OR home_goals IS NOT NULL)
);
CREATE INDEX fixtures_season_matchweek ON public.fixtures(season, matchweek, kickoff_at);
CREATE TABLE public.fixture_changes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    match_id bigint NOT NULL REFERENCES public.fixtures(match_id),
    old_kickoff timestamptz NOT NULL, new_kickoff timestamptz NOT NULL,
    old_status text NOT NULL, new_status text NOT NULL,
    observed_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE public.user_predictions (
    user_id uuid NOT NULL REFERENCES auth.users(id),
    match_id bigint NOT NULL REFERENCES public.fixtures(match_id),
    home double precision, draw double precision, away double precision,
    official_pick text CHECK (official_pick IN ('H','D','A')),
    submitted_at timestamptz, updated_at timestamptz, revealed_at timestamptz,
    PRIMARY KEY (user_id, match_id),
    CHECK (
      (official_pick IS NULL AND home IS NULL AND draw IS NULL AND away IS NULL AND submitted_at IS NULL AND revealed_at IS NOT NULL)
      OR
      (official_pick IS NOT NULL AND home IS NOT NULL AND draw IS NOT NULL AND away IS NOT NULL AND submitted_at IS NOT NULL
       AND home BETWEEN 0 AND 100 AND draw BETWEEN 0 AND 100 AND away BETWEEN 0 AND 100
       AND abs(home + draw + away - 100) <= 0.000001
       AND CASE official_pick WHEN 'H' THEN home WHEN 'D' THEN draw ELSE away END = greatest(home,draw,away))
    )
);
CREATE INDEX user_predictions_match ON public.user_predictions(match_id);
ALTER TABLE public.fixtures ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.fixture_changes ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_predictions ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_prediction_read ON public.user_predictions FOR SELECT TO authenticated USING (auth.uid() = user_id);
-- All mutations use FastAPI transactions; browser clients cannot write directly.
REVOKE ALL ON public.fixtures, public.fixture_changes, public.user_predictions FROM anon, authenticated;
GRANT SELECT ON public.user_predictions TO authenticated;
REVOKE ALL ON public.model_predictions FROM anon, authenticated;

CREATE FUNCTION public.protect_model_predictions() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    RAISE EXCEPTION 'Stored model predictions are immutable';
END;
$$;
CREATE TRIGGER model_predictions_no_update_delete BEFORE UPDATE OR DELETE ON public.model_predictions
FOR EACH ROW EXECUTE FUNCTION public.protect_model_predictions();
CREATE TRIGGER model_predictions_no_truncate BEFORE TRUNCATE ON public.model_predictions
FOR EACH STATEMENT EXECUTE FUNCTION public.protect_model_predictions();

CREATE FUNCTION public.guard_user_prediction() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog AS $$
DECLARE deadline timestamptz; fixture_status text;
BEGIN
    SELECT lock_at,status INTO deadline,fixture_status FROM public.fixtures WHERE match_id=NEW.match_id FOR UPDATE;
    IF TG_OP = 'UPDATE' THEN
        IF NEW.user_id <> OLD.user_id OR NEW.match_id <> OLD.match_id THEN
            RAISE EXCEPTION 'Prediction identity is immutable';
        END IF;
        IF OLD.revealed_at IS NOT NULL AND NEW IS DISTINCT FROM OLD THEN
            RAISE EXCEPTION 'Revealed predictions are permanently locked';
        END IF;
        IF ROW(NEW.home,NEW.draw,NEW.away,NEW.official_pick,NEW.submitted_at,NEW.updated_at)
           IS DISTINCT FROM ROW(OLD.home,OLD.draw,OLD.away,OLD.official_pick,OLD.submitted_at,OLD.updated_at)
           AND (clock_timestamp() >= deadline OR fixture_status NOT IN ('TIMED','SCHEDULED')) THEN
            RAISE EXCEPTION 'Prediction deadline passed';
        END IF;
    ELSIF NEW.official_pick IS NOT NULL AND (clock_timestamp() >= deadline OR fixture_status NOT IN ('TIMED','SCHEDULED')) THEN
        RAISE EXCEPTION 'Prediction deadline passed';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER user_prediction_guard BEFORE INSERT OR UPDATE ON public.user_predictions
FOR EACH ROW EXECUTE FUNCTION public.guard_user_prediction();
