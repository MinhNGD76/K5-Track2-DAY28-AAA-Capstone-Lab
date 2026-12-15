import duckdb

from lake import TOPICS

FIELDS = {
    "accounts": ["display_name", "region", "segment", "status", "credit_vnd"],
    "orders": ["account_id", "amount_vnd", "status"],
    "credit_requests": ["account_id", "requested_vnd", "reason", "status", "idempotency_key"],
}


def silver(lake):
    bronze = lake.read("bronze/cdc")
    if bronze is None:
        raise RuntimeError("Bronze has not been initialized")
    counts = {}
    changed = False
    with duckdb.connect(config={"threads": 2}) as db:
        db.register("events", bronze)
        for topic in TOPICS:
            name = topic.split(".")[-1]
            expressions = ["key_id AS id"]
            for field in FIELDS[name]:
                dtype = "BIGINT" if field.endswith("_vnd") else "VARCHAR"
                expressions.append(f"CAST(after_json ->> '{field}' AS {dtype}) AS {field}")
            expressions.append("CAST(after_json ->> 'updated_at' AS TIMESTAMPTZ) AS updated_at")
            # Rank deletes alongside upserts to avoid resurrecting a deleted key.
            query = f"""
                WITH ranked AS (
                    SELECT *, ROW_NUMBER() OVER (
                        PARTITION BY key_id ORDER BY offset_id DESC
                    ) AS rank_id
                    FROM events WHERE topic = ?
                )
                SELECT {", ".join(expressions)} FROM ranked
                WHERE rank_id = 1 AND op <> 'd'
                ORDER BY key_id
            """
            rows = db.execute(query, [topic]).fetch_arrow_table()
            path = "silver/" + name
            previous = lake.read(path)
            if previous is None or not rows.equals(previous.cast(rows.schema)):
                lake.write(path, rows, "overwrite")
                changed = True
            counts[path] = len(rows)
    return {"changed": changed, "rows": sum(counts.values())}, counts
