"""Create and remove a private Compose project using the fixtures from #9."""
import argparse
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


def run(with_mcp=False):
    extra = []
    if with_mcp:
        os.environ["JWT_SECRET"] = secrets.token_hex(32)
        # Compose validates all Gateway variables even for direct MCP tests.
        os.environ["A2A_TOKEN"] = secrets.token_hex(32)
        for key in ("MASTER_KEY", "KEY_AGENT_API", "KEY_RESEARCH", "KEY_PIPELINE", "KEY_MCP_KNOWLEDGE"):
            os.environ["LITELLM_" + key] = "sk-" + secrets.token_hex(16)
        cdc.COMPOSE.extend(["-f", "../compose.gateway.yml", "-f", "../pipeline/tests/mcp.yaml",
                            "--profile", "agents"])
        extra.extend(["mcp-data", "mcp-actions"])
    for name in ("PG_ADMIN_PASSWORD", "CDC_PASSWORD", "INGEST_DB_PASSWORD", "APP_DB_PASSWORD",
                 "AIRFLOW_DB_PASSWORD", "LITELLM_DB_PASSWORD", "LANGFUSE_DB_PASSWORD",
                 "AGENT_DB_PASSWORD", "QDRANT_API_KEY", "MINIO_ROOT_PASSWORD", "PIPELINE_TOKEN",
                 "LITELLM_KEY_PIPELINE"):
        os.environ[name] = secrets.token_hex(20)
    os.environ["MINIO_ROOT_USER"] = "day28admin"
    os.environ["CDC_HOST_PORT"] = "0"
    try:
        cdc.compose("up", "--build", "--wait", "--wait-timeout", "200",
                    "postgres", "connect", "pipeline", "minio", *extra, timeout=600)
        cdc.compose("run", "--rm", "--no-deps", "minio-init")
        check("init")
        print(cdc.compose("exec", "-T", "pipeline", "python", "-", "/app/data/documents/policies.json",
                          data=Path(__file__).with_name("contracts_test.py").read_bytes()), flush=True)
        cdc.compose("run", "--build", "--rm", "--no-deps", "register-cdc")
        cdc.wait_running()
        counts = {t.split(".")[1]: int(cdc.sql(f"SELECT count(*) FROM {t}")) for t in cdc.TABLES}
        check("snapshot", json.dumps(counts))
        if with_mcp:
            print(cdc.compose("exec", "-T", "mcp-data", "python", "selftest.py"), flush=True)
            check_mcp("snapshot")
        account = "C-" + str(secrets.randbelow(10**9) + 10**9)
        for phase, query in [
            ("insert", f"INSERT INTO crm.accounts VALUES ('{account}','Test','Test','sme','active',1000000,now())"),
            ("update", f"UPDATE crm.accounts SET credit_vnd = credit_vnd * 2 WHERE id = '{account}'"),
            ("invalid", f"UPDATE crm.accounts SET credit_vnd = 401000000 WHERE id = '{account}'"),
            ("repair", f"UPDATE crm.accounts SET credit_vnd = 3000000 WHERE id = '{account}'"),
            ("delete", f"DELETE FROM crm.accounts WHERE id = '{account}'"),
        ]:
            check(phase, account, cdc.sql(query + " RETURNING credit_vnd"))
            if with_mcp:
                check_mcp(phase, account)
        if with_mcp:
            check_actions()
        check("quarantine")
        check("documents")
    except Exception:
        print(cdc.compose("logs", "--tail", "50", "pipeline"))
        raise
    finally:
        cdc.compose("down", "-v", "--timeout", "10", "--rmi", "local")


def check_actions():
    def requests():
        return json.loads(cdc.sql("SELECT json_object_agg(id, account_id) FROM erp.credit_requests"))

    before = requests()
    print(cdc.compose("exec", "-T", "mcp-actions", "python", "selftest.py"), flush=True)
    after = requests()
    ids = sorted(after.keys() - before.keys())
    # The Gateway self-test submits two distinct keys, each retried for the same customer.
    assert len(ids) == 2 and before.items() <= after.items()
    account = after[ids[0]]
    assert after[ids[1]] == account
    check("actions", account, json.dumps(ids))
    check_mcp("actions", account, *ids)


def check_mcp(phase, account="", *ids):
    print(cdc.compose("exec", "-T", "mcp-data", "python", "-", phase, account, *ids,
                      data=Path(__file__).with_name("check_mcp.py").read_bytes()), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mcp", action="store_true", help="Verify MCP Actions and MCP Data against published Gold")
    run(parser.parse_args().mcp)
