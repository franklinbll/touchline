-- Additive metadata only. Never backfill invented cutoffs for existing predictions.
CREATE TABLE public.prediction_provenance (
    match_id bigint PRIMARY KEY REFERENCES public.model_predictions(match_id),
    data_cutoff_at timestamptz NOT NULL,
    snapshot_observed_at timestamptz NOT NULL,
    generated_at timestamptz NOT NULL,
    snapshot_sha256 text NOT NULL CHECK (snapshot_sha256 ~ '^[0-9a-f]{64}$'),
    features jsonb NOT NULL CHECK (jsonb_typeof(features) = 'object'),
    release_reason text NOT NULL,
    CHECK (snapshot_observed_at < data_cutoff_at AND data_cutoff_at <= generated_at)
);
ALTER TABLE public.prediction_provenance ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.prediction_provenance FROM anon, authenticated;
CREATE TRIGGER prediction_provenance_no_update_delete BEFORE UPDATE OR DELETE ON public.prediction_provenance
FOR EACH ROW EXECUTE FUNCTION public.protect_model_predictions();
CREATE TRIGGER prediction_provenance_no_truncate BEFORE TRUNCATE ON public.prediction_provenance
FOR EACH STATEMENT EXECUTE FUNCTION public.protect_model_predictions();
