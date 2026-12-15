"""End-to-end smoke test in a disposable Compose project, with no host DB ports."""
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from urllib.request import urlopen

HERE = Path(__file__).resolve().parent
TABLES = ("crm.accounts", "erp.orders", "erp.credit_requests")
COMPOSE = ["docker", "compose", "-p", "cdc-test-" + secrets.token_hex(5),
           "-f", "compose.yaml", "-f", "test.postgres.yaml"]


def compose(*args, data=None, timeout=180):
    return subprocess.run(COMPOSE + list(args), cwd=HERE, check=True, input=data,
                          stdout=subprocess.PIPE, timeout=timeout).stdout.decode().strip()


def sql(query):
    return compose("exec", "-T", "postgres", "psql", "-XAtq", "-U", "postgres",
                   "-d", "capstone", "-v", "ON_ERROR_STOP=1", data=query.encode())


def wait_running():
    address = compose("port", "connect", "8083")
    for _ in range(60):
        with urlopen(f"http://{address}/connectors/day28-postgres/status", timeout=5) as response:
            status = json.load(response)
        states = [status["connector"]["state"]] + [t["state"] for t in status["tasks"]]
        if states == ["RUNNING", "RUNNING"]:
            print("Connector and task RUNNING", flush=True)
            return
        if "FAILED" in states:
            break
        time.sleep(1)
    raise RuntimeError(f"Unexpected connector/task states: {states}")


def check_topic(table):
    topic = "vin." + table
    expected = set(sql(f"SELECT id FROM {table}").splitlines())
    count = len(expected)
    if not count:
        raise AssertionError(f"Empty seed table: {table}")
    test_update = table == "crm.accounts"
    cmd = COMPOSE + ["exec", "-T", "kafka", "/opt/kafka/bin/kafka-console-consumer.sh",
                     "--bootstrap-server", "kafka:9092", "--topic", topic,
                     "--from-beginning", "--timeout-ms", "45000",
                     "--max-messages", str(count + int(test_update)),
                     "--property", "print.key=true"]
    with subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.PIPE) as consumer:
        try:
            for _ in range(count):
                key, event = read_event(consumer)
                source = event["source"]
                if (event["op"] != "r" or key["id"] != event["after"]["id"]
                        or table != source["schema"] + "." + source["table"]):
                    raise AssertionError(f"Invalid snapshot envelope in {topic}")
                expected.remove(key["id"])
            print(f"{topic}: {count} snapshot IDs matched SQL", flush=True)
            if test_update:
                check_update(consumer)
            if consumer.wait(timeout=15) != 0:
                raise AssertionError(f"Consumer failed for {topic}")
        finally:
            if consumer.poll() is None:
                consumer.kill()
    return count + int(test_update)


def check_update(consumer):
    start = time.monotonic()
    changed = sql("""
        UPDATE crm.accounts SET credit_vnd = credit_vnd - 1000000, updated_at = now()
        WHERE id = (SELECT min(id) FROM crm.accounts WHERE credit_vnd >= 1000000)
        RETURNING id, credit_vnd;
    """)
    key, event = read_event(consumer)
    elapsed = time.monotonic() - start
    row = event["after"]
    if (event["op"] != "u" or key["id"] != row["id"]
            or changed != f"{row['id']}|{row['credit_vnd']}" or elapsed > 10):
        raise AssertionError(f"Incorrect or late credit update after {elapsed:.2f}s")
    print(f"UPDATE matched SQL in {elapsed:.2f}s", flush=True)


def read_event(consumer):
    line = consumer.stdout.readline()
    if not line:
        raise AssertionError("Consumer stopped before all events arrived")
    key, value = line.decode().split("\t", 1)
    return json.loads(key), json.loads(value)


def main():
    for name in ("POSTGRES_PASSWORD", "CDC_PASSWORD", "INGEST_DB_PASSWORD", "APP_DB_PASSWORD",
                 "AIRFLOW_DB_PASSWORD", "LITELLM_DB_PASSWORD", "LANGFUSE_DB_PASSWORD", "AGENT_DB_PASSWORD"):
        os.environ[name] = secrets.token_hex(20)
    os.environ["CDC_HOST_PORT"] = "0"
    compose("config", "--quiet")
    try:
        compose("up", "-d", "--wait", "--wait-timeout", "120", "postgres", "kafka", "connect")
        seed = subprocess.check_output([sys.executable, str(HERE.parent / "data/seed.py")])
        sql(seed.decode())
        for _ in range(2):
            compose("run", "--rm", "--no-deps", "register-cdc")
            wait_running()
        expected = {f"vin.{table}:0:{check_topic(table)}" for table in TABLES}
        offsets = compose("exec", "-T", "kafka", "/opt/kafka/bin/kafka-get-offsets.sh",
                          "--bootstrap-server", "kafka:9092", "--topic", r"vin\..*")
        if set(offsets.splitlines()) != expected:
            raise AssertionError(f"Unexpected topics, partitions or duplicate events: {offsets}")
        print(offsets, flush=True)
    finally:
        compose("down", "-v", "--timeout", "10")


if __name__ == "__main__":
    main()
