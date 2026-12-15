"""Exercise the team's Data services in a fresh, isolated Compose project."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
TESTS = Path(__file__).resolve().parent
project = "day28-test-" + secrets.token_hex(5)
command = ["docker", "compose", "-p", project, "-f", "compose.yml", "-f", "compose.data.yml",
           "-f", "airflow/tests/override.yml", "--profile", "*"]


def compose(*args, data=None, capture=False):
    result = subprocess.run(command + list(args), cwd=ROOT, check=True, input=data,
                            stdout=subprocess.PIPE if capture else None, timeout=600)
    if capture:
        return result.stdout.decode().strip()


def sql(query):
    return compose("exec", "-T", "postgres", "psql", "-XAtq", "-U", "postgres", "-d", "capstone",
                   "-v", "ON_ERROR_STOP=1", data=query.encode(), capture=True)


def dag(case):
    opts = [] if case == "publish" else ["-e", "_AIRFLOW_DB_MIGRATE=", "-e", "CONNECTION_CHECK_MAX_COUNT=0"]
    compose("run", "--rm", "--no-deps", "-T", "-e", "PIPELINE_TOKEN", *opts, "airflow", "python", "-", case,
            data=(TESTS / "cases.py").read_bytes())


def main():
    for key in ("PG_ADMIN_PASSWORD", "CDC_PASSWORD", "INGEST_DB_PASSWORD", "APP_DB_PASSWORD",
                "AIRFLOW_DB_PASSWORD", "LITELLM_DB_PASSWORD", "LANGFUSE_DB_PASSWORD",
                "AGENT_DB_PASSWORD", "MINIO_ROOT_PASSWORD", "PIPELINE_TOKEN",
                "QDRANT_API_KEY", "LITELLM_KEY_PIPELINE"):
        os.environ[key] = secrets.token_hex(20)
    os.environ["MINIO_ROOT_USER"] = "day28admin"
    os.environ["CDC_HOST_PORT"] = "0"
    config = json.loads(compose("config", "--format", "json", capture=True))
    services = config["services"]
    for name in ("postgres", "kafka", "connect", "register-cdc", "pipeline", "airflow", "airflow-scheduler"):
        assert name in services, name
        svc = services[name]
        assert len(svc["profiles"]) == 1 and svc["mem_limit"]
        assert all(p["host_ip"] == "127.0.0.1" for p in svc.get("ports", []))
    if "--config" in sys.argv:
        print("Data Compose OK")
        return
    try:
        compose("build", "postgres", "pipeline", "register-cdc", "airflow", "airflow-scheduler")
        compose("up", "-d", "--wait", "--wait-timeout", "240", "postgres", "connect", "minio", "pipeline")
        assert sql("SELECT count(*) FROM crm.accounts") == "200"
        sql((ROOT / "postgres/test.sql").read_text(encoding="utf-8"))
        sql((ROOT / "data/test_load.sql").read_text(encoding="utf-8"))
        print("Postgres schema, grants and seed OK", flush=True)
        compose("run", "--rm", "--no-deps", "register-cdc")
        dag("publish")
        dag("idle")
        before = sql("SELECT max(gold_version) FROM serving.account_features")
        account, credit = sql("SELECT id,credit_vnd FROM crm.accounts WHERE segment='sme' ORDER BY id LIMIT 1").split("|")
        sql(f"UPDATE crm.accounts SET credit_vnd=401000000 WHERE id='{account}'")
        dag("invalid")
        assert sql("SELECT max(gold_version) FROM serving.account_features") == before
        sql(f"UPDATE crm.accounts SET credit_vnd={credit} WHERE id='{account}'")
        dag("repair")
        assert int(sql("SELECT max(gold_version) FROM serving.account_features")) > int(before)
        print("Serving stayed at", before, "during violation and advanced after repair", flush=True)
        if "--services" in sys.argv:
            compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "240", "airflow")
            compose("up", "-d", "--no-deps", "--wait", "--wait-timeout", "240", "airflow-scheduler")
            print("Airflow webserver and scheduler healthy", flush=True)
    finally:
        compose("down", "-v", "--timeout", "10", "--rmi", "local")


if __name__ == "__main__":
    main()
