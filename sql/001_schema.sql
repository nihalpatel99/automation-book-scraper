-- Current state: one row per book.
CREATE TABLE IF NOT EXISTS books (
    source_id       text PRIMARY KEY,          -- URL slug, stable between runs
    title           text NOT NULL,
    price_gbp       numeric(8,2) NOT NULL,
    rating          smallint NOT NULL CHECK (rating BETWEEN 1 AND 5),
    in_stock        boolean NOT NULL,
    row_hash        text NOT NULL,             -- fingerprint of the tracked columns
    is_active       boolean NOT NULL DEFAULT true,
    first_seen_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at    timestamptz NOT NULL DEFAULT now(),
    last_changed_at timestamptz NOT NULL DEFAULT now()
);

-- Monitoring: one row per run, including failed runs.
CREATE TABLE IF NOT EXISTS pipeline_runs (
    run_id      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    started_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz,
    status      text NOT NULL DEFAULT 'running'
                CHECK (status IN ('running', 'success', 'failed')),
    scraped     integer,
    inserted    integer,
    changed     integer,
    unchanged   integer,
    removed     integer,
    error       text
);

-- History: one row per detected change.
CREATE TABLE IF NOT EXISTS book_changes (
    change_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id      bigint NOT NULL REFERENCES pipeline_runs,
    source_id   text NOT NULL,
    change_type text NOT NULL CHECK (change_type IN ('new', 'changed', 'removed')),
    old_data    jsonb,
    new_data    jsonb,
    changed_at  timestamptz NOT NULL DEFAULT now()
);
