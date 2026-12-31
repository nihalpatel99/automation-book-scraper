"""Incremental load with change detection."""
import hashlib

import psycopg

MIN_RATIO = 0.8  # refuse a scrape that returns under 80% of the known countries

# Leave out the page's "Still current at" date: it changes daily, so every row would
# look changed on every run.
TRACKED = ("country", "updated_on", "latest_update", "warnings")


def row_hash(row: dict) -> str:
    text = "|".join(str(row[column]) for column in TRACKED)
    return hashlib.sha256(text.encode()).hexdigest()


def load(conn: psycopg.Connection, run_id: int, rows: list[dict]) -> dict:
    """Apply one scrape in a single transaction and return the counts."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM travel_advice WHERE is_active")
        known = cur.fetchone()[0]
        if not rows or len(rows) < known * MIN_RATIO:
            raise ValueError(f"Scrape returned {len(rows)} countries, {known} known. Not loading.")

        cur.execute(
            """CREATE TEMP TABLE stg (
                   source_id text PRIMARY KEY, country text, updated_on date,
                   latest_update text, warnings text, row_hash text
               ) ON COMMIT DROP"""
        )
        with cur.copy("COPY stg FROM STDIN") as copy:
            for r in rows:
                copy.write_row((r["source_id"], *(r[c] for c in TRACKED), row_hash(r)))

        # 1. Record what is different, before touching the main table.
        cur.execute(
            """INSERT INTO travel_advice_changes (run_id, source_id, change_type, old_data, new_data)
               SELECT %(run)s, s.source_id,
                      CASE WHEN b.source_id IS NULL THEN 'new' ELSE 'changed' END,
                      CASE WHEN b.source_id IS NOT NULL THEN jsonb_build_object(
                          'country', b.country, 'updated_on', b.updated_on,
                          'latest_update', b.latest_update, 'warnings', b.warnings,
                          'is_active', b.is_active) END,
                      jsonb_build_object(
                          'country', s.country, 'updated_on', s.updated_on,
                          'latest_update', s.latest_update, 'warnings', s.warnings,
                          'is_active', true)
               FROM stg s LEFT JOIN travel_advice b USING (source_id)
               WHERE b.source_id IS NULL OR b.row_hash <> s.row_hash OR NOT b.is_active""",
            {"run": run_id},
        )

        # 2. Insert new countries and update only those that changed.
        cur.execute(
            """INSERT INTO travel_advice AS t (source_id, country, updated_on,
                                       latest_update, warnings, row_hash)
               SELECT source_id, country, updated_on, latest_update, warnings, row_hash FROM stg
               ON CONFLICT (source_id) DO UPDATE SET
                   country = excluded.country, updated_on = excluded.updated_on,
                   latest_update = excluded.latest_update, warnings = excluded.warnings,
                   row_hash = excluded.row_hash, is_active = true, last_changed_at = now()
               WHERE t.row_hash <> excluded.row_hash OR NOT t.is_active"""
        )
        cur.execute(
            "UPDATE travel_advice b SET last_seen_at = now() FROM stg s WHERE b.source_id = s.source_id"
        )

        # 3. Countries missing from this scrape are deactivated, not deleted.
        cur.execute(
            """WITH gone AS (
                   UPDATE travel_advice b SET is_active = false, last_changed_at = now()
                   WHERE b.is_active
                     AND NOT EXISTS (SELECT 1 FROM stg s WHERE s.source_id = b.source_id)
                   RETURNING b.*)
               INSERT INTO travel_advice_changes (run_id, source_id, change_type, old_data)
               SELECT %(run)s, source_id, 'removed', jsonb_build_object(
                   'country', country, 'updated_on', updated_on,
                   'latest_update', latest_update, 'warnings', warnings) FROM gone""",
            {"run": run_id},
        )

        cur.execute(
            "SELECT change_type, count(*) FROM travel_advice_changes WHERE run_id = %s GROUP BY 1",
            (run_id,),
        )
        found = dict(cur.fetchall())

    new, changed = found.get("new", 0), found.get("changed", 0)
    return {
        "scraped": len(rows),
        "inserted": new,
        "changed": changed,
        "unchanged": len(rows) - new - changed,
        "removed": found.get("removed", 0),
    }
