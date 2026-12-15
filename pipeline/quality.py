import json
from pathlib import Path
from uuid import uuid4

import duckdb
import yaml

TABLES = ("accounts", "orders", "credit_requests")


class ContractViolation(Exception):
    pass


def rules(dataset):
    path = Path(__file__).with_name("contracts") / f"{dataset}.yaml"
    checks = yaml.safe_load(path.read_text(encoding="utf-8"))["quality"]
    return checks


def evaluate(db, dataset):
    return {name: db.execute(sql).fetchone()[0] for name, sql in rules(dataset).items()}


def rejected_rows(db, failed):
    rows = {}
    for name, sql in rules("silver").items():
        if name not in failed:
            continue
        if sql.startswith("SELECT count(*) FROM "):
            query = sql.replace("SELECT count(*)", "SELECT *", 1)
        elif "DISTINCT" in sql:
            column = sql.split("DISTINCT ")[1].split(")")[0]
            table = sql.split("FROM ")[1]
            query = f"SELECT * FROM {table} QUALIFY count(*) OVER (PARTITION BY {column}) > 1 OR {column} IS NULL"
        else:
            continue  # A missing table has no rows to quarantine.
        rows[name] = [json.loads(r[0]) for r in db.execute(f"SELECT to_json(t) FROM ({query}) t").fetchall()]
    return rows


def versions(lake):
    return {name: lake.delta("silver/" + name).version() for name in TABLES}


def register(db, lake, snapshot):
    for name, version in snapshot.items():
        db.register(name, lake.delta("silver/" + name, version).to_pyarrow_table())


def contract(lake):
    snapshot = versions(lake)
    with duckdb.connect(config={"threads": 2}) as db:
        register(db, lake, snapshot)
        checks = evaluate(db, "silver")
        failed = {name: n for name, n in checks.items() if n}
        rejected = rejected_rows(db, failed) if failed else {}
    report_id = str(uuid4())
    report = {"silver_versions": snapshot, "checks": checks, "failed": failed}
    lake.put(f"contracts/{report_id}.json", report)
    if failed:
        # Keep the rejected snapshot addressable even after Silver is repaired.
        lake.put(f"quarantine/contract/{report_id}.json", {**report, "rows": rejected})
        raise ContractViolation(failed)
    lake.put("checkpoints/approved.json", snapshot)
    return {"ok": True, "checks": len(checks), "changed": True}, {"contracts/" + report_id + ".json": 1}


def approved(lake):
    snapshot = versions(lake)
    if snapshot != lake.get("checkpoints/approved.json"):
        raise ContractViolation({"silver_not_approved": 1})
    return snapshot
