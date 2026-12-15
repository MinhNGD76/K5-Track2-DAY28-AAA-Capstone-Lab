"""Create and remove a private Compose project using the fixtures from #9."""
import json
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cdc"))
import test_cdc as cdc

# Use a fresh project to run the team services and MinIO init job.
cdc.COMPOSE = ["docker", "compose", "-p", "pipeline-test-" + secrets.token_hex(5),
               "-f", "../compose.yml", "-f", "../compose.core.yml", "-f", "../compose.data.yml",
               "-f", "../pipeline/tests/ports.yaml", "--profile", "core", "--profile", "data"]


def check(*args):
    print(cdc.compose("exec", "-T", "pipeline", "python", "-", *args,
                      data=Path(__file__).with_name("check.py").read_bytes()), flush=True)


def run():
    for name in ("PG_ADMIN_PASSWORD", "CDC_PASSWORD", "INGEST_DB_PASSWORD", "APP_DB_PASSWORD",
                 "AIRFLOW_DB_PASSWORD", "LITELLM_DB_PASSWORD", "LANGFUSE_DB_PASSWORD",
                 "AGENT_DB_PASSWORD", "QDRANT_API_KEY", "MINIO_ROOT_PASSWORD", "PIPELINE_TOKEN",
                 "LITELLM_KEY_PIPELINE"):
        os.environ[name] = secrets.token_hex(20)
    os.environ["MINIO_ROOT_USER"] = "day28admin"
    os.environ["CDC_HOST_PORT"] = "0"
    try:
        cdc.compose("up", "--build", "--wait", "--wait-timeout", "200",
                    "postgres", "connect", "pipeline", "minio", timeout=600)
        cdc.compose("run", "--rm", "--no-deps", "minio-init")
        check("init")
        print(cdc.compose("exec", "-T", "pipeline", "python", "-", "/app/data/documents/policies.json",
                          data=Path(__file__).with_name("contracts_test.py").read_bytes()), flush=True)
        cdc.compose("run", "--build", "--rm", "--no-deps", "register-cdc")
        cdc.wait_running()
        counts = {t.split(".")[1]: int(cdc.sql(f"SELECT count(*) FROM {t}")) for t in cdc.TABLES}
        check("snapshot", json.dumps(counts))
        account = "C-" + str(secrets.randbelow(10**9) + 10**9)
        for phase, query in [
            ("insert", f"INSERT INTO crm.accounts VALUES ('{account}','Test','Test','sme','active',1000000,now())"),
            ("update", f"UPDATE crm.accounts SET credit_vnd = credit_vnd * 2 WHERE id = '{account}'"),
            ("invalid", f"UPDATE crm.accounts SET credit_vnd = 401000000 WHERE id = '{account}'"),
            ("repair", f"UPDATE crm.accounts SET credit_vnd = 3000000 WHERE id = '{account}'"),
            ("delete", f"DELETE FROM crm.accounts WHERE id = '{account}'"),
        ]:
            check(phase, account, cdc.sql(query + " RETURNING credit_vnd"))
        check("quarantine")
    except Exception:
        print(cdc.compose("logs", "--tail", "50", "pipeline"))
        raise
    finally:
        cdc.compose("down", "-v", "--timeout", "10", "--rmi", "local")


if __name__ == "__main__":
    run()
