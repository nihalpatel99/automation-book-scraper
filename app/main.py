"""HTTP wrapper, so n8n can start a run and check freshness."""
import os

import psycopg
from fastapi import FastAPI, HTTPException

from app.load import load
from app.scrape import scrape

DATABASE_URL = os.environ["DATABASE_URL"]
MAX_AGE_HOURS = int(os.getenv("MAX_AGE_HOURS", "26"))
SOURCE = "travel_advice"
LOCK_ID = 60601  # any fixed number; stops two runs overlapping

app = FastAPI(title="Web acquisition pipeline")


@app.post("/run")
def run() -> dict:
    with psycopg.connect(DATABASE_URL, autocommit=True) as conn:
        if not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]:
            raise HTTPException(409, "A run is already in progress")
        run_id = conn.execute(
            "INSERT INTO pipeline_runs (source) VALUES (%s) RETURNING run_id", (SOURCE,)
        ).fetchone()[0]
        try:
            counts = load(conn, run_id, scrape())
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:1000]
            conn.execute(
                """UPDATE pipeline_runs SET status = 'failed', finished_at = now(), error = %s
                   WHERE run_id = %s""",
                (error, run_id),
            )
            raise HTTPException(500, {"run_id": run_id, "error": error}) from exc
        conn.execute(
            """UPDATE pipeline_runs SET status = 'success', finished_at = now(),
                   scraped = %(scraped)s, inserted = %(inserted)s, changed = %(changed)s,
                   unchanged = %(unchanged)s, removed = %(removed)s
               WHERE run_id = %(run_id)s""",
            {**counts, "run_id": run_id},
        )
        return {"run_id": run_id, "status": "success", **counts}


@app.get("/health")
def health() -> dict:
    """503 when there has been no successful run recently."""
    with psycopg.connect(DATABASE_URL) as conn:
        last, fresh = conn.execute(
            """SELECT max(finished_at), max(finished_at) > now() - make_interval(hours => %s)
               FROM pipeline_runs WHERE status = 'success' AND source = %s""",
            (MAX_AGE_HOURS, SOURCE),
        ).fetchone()
    if not fresh:
        raise HTTPException(503, f"No successful run in {MAX_AGE_HOURS}h. Last: {last}")
    return {"status": "ok", "last_success": last}
