"""Runs inside the pipeline container against the live HTTP service and bucket."""
import json
import os
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import boto3
import psycopg
from confluent_kafka import Producer
from deltalake import DeltaTable

endpoint = "http://minio:9000"
options = dict(AWS_ENDPOINT_URL=endpoint, AWS_ALLOW_HTTP="true", AWS_REGION="us-east-1",
               AWS_ACCESS_KEY_ID=os.environ["MINIO_ROOT_USER"],
               AWS_SECRET_ACCESS_KEY=os.environ["MINIO_ROOT_PASSWORD"])
s3 = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1",
                  aws_access_key_id=options["AWS_ACCESS_KEY_ID"],
                  aws_secret_access_key=options["AWS_SECRET_ACCESS_KEY"])
url = "http://localhost:28116"
token = os.environ["PIPELINE_TOKEN"]


def step(name, auth=token, status=200):
    req = Request(url + "/steps/" + name, b'{"airflow_run_id":"test"}',
                  {"Content-Type": "application/json", "Authorization": "Bearer " + auth})
    try:
        with urlopen(req, timeout=70) as res:
            assert res.status == status
            return json.load(res)
    except HTTPError as exc:
        assert exc.code == status, (exc.code, exc.read())


def table(path):
    delta = DeltaTable("s3://lake/" + path, storage_options=options)
    return delta.to_pyarrow_dataset().to_table(use_threads=False)


def objects(prefix):
    return s3.list_objects_v2(Bucket="lake", Prefix=prefix).get("Contents", [])


def ingest(count):
    total = 0
    for _ in range(15):
        result = step("bronze")
        total += result["rows"]
        if total >= count:
            break
        time.sleep(1)
    assert total == count, (total, count)
    assert step("bronze")["changed"] is False
    step("silver")


def get(path, status=200):
    req = Request(url + path, headers={"Authorization": "Bearer " + token})
    try:
        with urlopen(req, timeout=40) as res:
            assert res.status == status
            return json.load(res)
    except HTTPError as exc:
        assert exc.code == status, (exc.code, exc.read())


def publish(account=None, credit=None):
    before = get("/publication") if account else None
    assert step("contract")["checks"] >= 15
    step("gold")
    if before:
        assert get("/publication") == before
        assert get("/gold/account_facts")["gold_version"] == before["gold_version"]
    step("publish")
    manifest = get("/publication")
    version = manifest["gold_version"]
    if before:
        assert version > before["gold_version"]
    else:
        assert step("gold")["changed"] is False
        assert step("publish")["changed"] is False
        assert get("/publication") == manifest
    if account and phase != "delete":
        row = get("/facts/" + account)
        assert row["credit_vnd"] == int(credit) and row["gold_version"] == version
    elif account:
        get("/facts/" + account, 404)
    totals = {}
    for order in table("silver/orders").to_pylist():
        if order["status"] in ("confirmed", "paid"):
            key = order["account_id"]
            totals[key] = totals.get(key, 0) + order["amount_vnd"]
    with psycopg.connect(host="postgres", dbname="capstone", user="ingest",
                         password=os.environ["INGEST_DB_PASSWORD"]) as conn:
        serving = conn.execute("SELECT account_id,confirmed_total_vnd,gold_version FROM serving.account_features").fetchall()
    assert len(serving) == len(table("silver/accounts"))
    rows = []
    while len(rows) < len(serving):
        page = get(f"/gold/account_facts?offset={len(rows)}&limit=80&gold_version={version}")
        assert page["gold_version"] == version and page["total"] == len(serving)
        assert 0 < len(page["rows"]) <= 80
        rows.extend(page["rows"])
    assert [r["account_id"] for r in rows] == sorted(key for key, _, _ in serving)
    assert all(r["confirmed_total_vnd"] == totals.get(r["account_id"], 0) for r in rows)
    assert get("/facts/" + rows[0]["account_id"]) == {**rows[0], "gold_version": version}
    get(f"/gold/account_facts?gold_version={version + 1}", 409)
    assert all(v == version and amount == totals.get(key, 0) for key, amount, v in serving)
    assert sum(r["confirmed_total_vnd"] for r in get("/gold/region_summary")["rows"]) == sum(totals.values())
    assert get("/tables")["gold/account_facts"]["version"] == version
    assert len(get("/lineage/events?limit=2")) == 2
    print("Published", version, "serving rows", len(serving), "totals matched Silver")


phase = sys.argv[1]
if phase == "init":
    s3.head_bucket(Bucket="lake")
    get("/gold/account_facts", 404)
    try:
        urlopen(url + "/gold/account_facts", timeout=10)
    except HTTPError as exc:
        assert exc.code == 401
    else:
        raise AssertionError("Gold exposed without a token")
    get("/gold/account_facts?limit=0", 422)
    assert urlopen(url + "/health").status == 200
    step("bronze", "wrong", 401)
    step("silver", status=500)
elif phase == "documents":
    import tempfile
    from pathlib import Path
    import documents
    from lake import Lake
    from quality import ContractViolation

    lake = Lake()
    source = json.loads(documents.SOURCE.read_text(encoding="utf-8"))
    step("docs_bronze")
    step("docs_silver")
    step("docs_contract")
    version = lake.delta(documents.BRONZE).version()
    approval = lake.get(documents.APPROVED)
    with tempfile.TemporaryDirectory() as tmp:
        documents.SOURCE = Path(tmp) / "duplicate.json"
        for duplicate in (source[0], {**source[0], "content": "conflicting revision"}):
            documents.SOURCE.write_text(json.dumps(source + [duplicate]), encoding="utf-8")
            try:
                documents.docs_bronze(lake)
            except ContractViolation as exc:
                assert exc.args[0] == {"documents_unique": 1}
            else:
                raise AssertionError("Duplicate document ID accepted")
            assert lake.delta(documents.BRONZE).version() == version
            assert lake.get(documents.APPROVED) == approval
    assert len(objects("quarantine/contract/docs-")) == 2
    assert not step("docs_bronze")["changed"]
    print("Documents OK: duplicate IDs rejected, Bronze and approval unchanged")
elif phase == "snapshot":
    counts = json.loads(sys.argv[2])
    producer = Producer({"bootstrap.servers": "kafka:9092"})
    for _ in range(60):
        topics = producer.list_topics(timeout=5).topics
        if {"vin.crm.accounts", "vin.erp.orders", "vin.erp.credit_requests"} <= topics.keys():
            break
        time.sleep(1)
    ingest(sum(counts.values()))
    assert len(table("bronze/cdc")) == sum(counts.values())
    for name, n in counts.items():
        assert len(table("silver/" + name)) == n
    assert not step("silver")["changed"]
    publish()
    print("Snapshot and replay:", counts)
elif phase in ("insert", "update", "repair", "delete"):
    ingest(1)
    rows = [r for r in table("silver/accounts").to_pylist() if r["id"] == sys.argv[2]]
    if phase == "delete":
        assert not rows
    else:
        assert len(rows) == 1 and rows[0]["credit_vnd"] == int(sys.argv[3])
    publish(sys.argv[2], sys.argv[3])
    print(phase, "OK")
elif phase == "invalid":
    before = get("/publication")
    facts = get("/facts/" + sys.argv[2])
    ingest(1)
    step("contract", status=422)
    step("gold", status=422)
    step("publish", status=422)
    assert get("/publication") == before and facts == get("/facts/" + sys.argv[2])
    assert get("/gold/account_facts")["gold_version"] == before["gold_version"]
    assert get("/tables")["gold/account_facts"]["version"] == before["gold_version"]
    assert objects("quarantine/contract/") and objects("contracts/")
    obj = objects("quarantine/contract/")[0]
    rejected = json.load(s3.get_object(Bucket="lake", Key=obj["Key"])["Body"])
    assert rejected["rows"]["segment_cap"][0]["id"] == sys.argv[2]
    print("Over-cap: 422, quarantine, publication and Gold unchanged")
elif phase == "actions":
    account, ids = sys.argv[2], json.loads(sys.argv[3])
    path = "/facts/" + account
    before = get(path)
    ingest(len(ids))
    requests = table("silver/credit_requests").to_pylist()
    added = [r for r in requests if r["id"] in ids]
    assert sorted(r["id"] for r in added) == ids
    assert all(r["account_id"] == account and r["status"] == "submitted" for r in added)
    assert get(path) == before
    publish()
    after = get(path)
    assert after["gold_version"] > before["gold_version"]
    assert after["confirmed_total_vnd"] == before["confirmed_total_vnd"]
    assert after["open_requests"] == before["open_requests"] + len(ids)
    print("Actions: Silver requests", len(requests), "open_requests", before["open_requests"], "->", after["open_requests"])
elif phase == "quarantine":
    producer = Producer({"bootstrap.servers": "kafka:9092"})
    for value in [b"bad json", b'{"op":"c","after":null}', b'[]']:
        producer.produce("vin.crm.accounts", key=b'{"id":"C-99"}', value=value)
    assert producer.flush(10) == 0
    n = len(table("bronze/cdc"))
    assert step("bronze")["quarantined"] == 3
    assert step("bronze")["quarantined"] == 0
    assert len(table("bronze/cdc")) == n and len(objects("quarantine/cdc/")) == 3
    events = [json.load(s3.get_object(Bucket="lake", Key=o["Key"])["Body"])
              for o in objects("lineage/")]
    assert {e["eventType"] for e in events} == {"START", "COMPLETE", "FAIL"}
    for event in events:
        assert sum(e["run"] == event["run"] for e in events) == 2
        if event["eventType"] == "COMPLETE":
            assert event["outputs"]
            for output in event["outputs"]:
                assert output["outputFacets"]["outputStatistics"]["rowCount"] >= 0
    metrics = urlopen(url + "/metrics").read().decode()
    assert "day28_pipeline_cdc_delay_seconds" in metrics
    assert 'day28_pipeline_steps_total{outcome="ok",step="bronze"}' in metrics
    assert 'day28_pipeline_steps_total{outcome="error",step="silver"}' in metrics
    assert "day28_pipeline_gold_version " in metrics and "day28_pipeline_published_seconds " in metrics
    print("Quarantine, lineage and metrics OK")
