-- Label each run with its source. Existing runs came from the sandbox.
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'books';

-- Current state: one row per country or territory.
CREATE TABLE IF NOT EXISTS travel_advice (
    source_id       text PRIMARY KEY,          -- URL slug, such as 'thailand'
    country         text NOT NULL,
    updated_on      date NOT NULL,             -- "Updated" date on the page
    latest_update   text NOT NULL,             -- what the publisher says changed
    warnings        text NOT NULL,             -- "advises against" banners, '' if none
    row_hash        text NOT NULL,
    is_active       boolean NOT NULL DEFAULT true,
    first_seen_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at    timestamptz NOT NULL DEFAULT now(),
    last_changed_at timestamptz NOT NULL DEFAULT now()
);

-- History: one row per detected change.
CREATE TABLE IF NOT EXISTS travel_advice_changes (
    change_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      bigint NOT NULL REFERENCES pipeline_runs,
    source_id   text NOT NULL,
    change_type text NOT NULL CHECK (change_type IN ('new', 'changed', 'removed')),
    old_data    jsonb,
    new_data    jsonb,
    changed_at  timestamptz NOT NULL DEFAULT now()
);
