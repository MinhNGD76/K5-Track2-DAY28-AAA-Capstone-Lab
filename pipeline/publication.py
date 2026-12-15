import os
from datetime import datetime, timezone

import duckdb
import psycopg
from prometheus_client import Gauge

from bronze import DELAY
from quality import ContractViolation, approved, register

VERSION = Gauge("day28_pipeline_gold_version", "Published Delta version")
PUBLISHED = Gauge("day28_pipeline_published_seconds", "Published UTC epoch seconds")
MANIFEST = "manifests/latest.json"
STAGED = "checkpoints/gold.json"

FACTS = """
    WITH sales AS (
        SELECT account_id, count(*) AS confirmed_count, sum(amount_vnd)::BIGINT AS confirmed_total_vnd
        FROM orders WHERE status IN ('confirmed','paid') GROUP BY account_id
    ), requests AS (
        SELECT account_id, count(*) AS open_requests FROM credit_requests
        WHERE status='submitted' GROUP BY account_id
    )
    SELECT a.id AS account_id, a.region, a.credit_vnd,
           coalesce(s.confirmed_count,0) AS confirmed_count,
           coalesce(s.confirmed_total_vnd,0) AS confirmed_total_vnd,
           coalesce(r.open_requests,0) AS open_requests
    FROM accounts a LEFT JOIN sales s ON a.id=s.account_id
    LEFT JOIN requests r ON a.id=r.account_id ORDER BY a.id
"""
REGIONS = """
    SELECT region, count(*) AS account_count, sum(credit_vnd)::BIGINT AS credit_vnd,
           sum(confirmed_count)::BIGINT AS confirmed_count,
           sum(confirmed_total_vnd)::BIGINT AS confirmed_total_vnd,
           sum(open_requests)::BIGINT AS open_requests
    FROM facts GROUP BY region ORDER BY region
"""
UPSERT = """
    INSERT INTO serving.account_features
        (account_id, region, credit_vnd, confirmed_count, confirmed_total_vnd, open_requests, gold_version)
    VALUES (%(account_id)s, %(region)s, %(credit_vnd)s, %(confirmed_count)s,
            %(confirmed_total_vnd)s, %(open_requests)s, %(gold_version)s)
    ON CONFLICT (account_id) DO UPDATE SET
        region=excluded.region, credit_vnd=excluded.credit_vnd,
        confirmed_count=excluded.confirmed_count, confirmed_total_vnd=excluded.confirmed_total_vnd,
        open_requests=excluded.open_requests, gold_version=excluded.gold_version
"""


def gold(lake):
    snapshot = approved(lake)
    stage = lake.get(STAGED)
    if stage and stage["silver_versions"] == snapshot:
        return {"changed": False, "gold_version": stage["gold_version"]}, stage["counts"]
    with duckdb.connect(config={"threads": 2}) as db:
        register(db, lake, snapshot)
        facts = db.execute(FACTS).fetch_arrow_table()
        db.register("facts", facts)
        regions = db.execute(REGIONS).fetch_arrow_table()
    counts = {"gold/account_facts": len(facts), "gold/region_summary": len(regions)}
    lake.write("gold/account_facts", facts, "overwrite")
    lake.write("gold/region_summary", regions, "overwrite")
    # Each Delta table has an independent history. Readers must pin both versions.
    stage = {"silver_versions": snapshot, "counts": counts,
             "gold_version": lake.delta("gold/account_facts").version(),
             "region_version": lake.delta("gold/region_summary").version()}
    lake.put(STAGED, stage)
    return {"changed": True, "gold_version": stage["gold_version"]}, counts


def update_metrics(manifest):
    VERSION.set(manifest["gold_version"])
    PUBLISHED.set(datetime.fromisoformat(manifest["published_at"]).timestamp())


def publish(lake):
    snapshot = approved(lake)
    stage = lake.get(STAGED)
    if not stage or stage["silver_versions"] != snapshot:
        raise ContractViolation({"gold_not_ready": 1})
    version = stage["gold_version"]
    counts = {"serving.account_features": stage["counts"]["gold/account_facts"], MANIFEST: 1}
    previous = lake.get(MANIFEST)
    if previous and previous["gold_version"] == version:
        update_metrics(previous)
        return {"changed": False, **previous}, counts
    rows = lake.delta("gold/account_facts", version).to_pyarrow_table().to_pylist()
    with psycopg.connect(host="postgres", dbname="capstone", user="ingest",
                         password=os.environ["INGEST_DB_PASSWORD"], connect_timeout=10) as conn:
        with conn.cursor() as cur:
            cur.executemany(UPSERT, (dict(row, gold_version=version) for row in rows))
            cur.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s))",
                        ([row["account_id"] for row in rows],))
    manifest = {**stage, "published_at": datetime.now(timezone.utc).isoformat(),
                "cdc_delay": DELAY._value.get()}
    lake.put(MANIFEST, manifest)
    update_metrics(manifest)
    return {"changed": True, **manifest}, counts
