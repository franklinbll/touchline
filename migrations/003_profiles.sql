-- Existing application database via DATABASE_URL; Supabase Auth verifies identity.
-- No cross-database foreign key and no account synchronization is needed.
CREATE TABLE public.profiles (
    user_id uuid PRIMARY KEY,
    display_name text CHECK (display_name IS NULL OR
        (char_length(display_name) BETWEEN 1 AND 50 AND display_name = btrim(display_name)
         AND display_name !~ '[[:cntrl:]]')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
REVOKE ALL ON public.profiles FROM PUBLIC;
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
-- Browser roles, if present (e.g. a Supabase-hosted development database), get no access.
DO $$ BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='anon') THEN
        REVOKE ALL ON public.profiles FROM anon;
    END IF;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname='authenticated') THEN
        REVOKE ALL ON public.profiles FROM authenticated;
    END IF;
END $$;
-- Use the existing trusted backend owner connection, never browser database credentials.

