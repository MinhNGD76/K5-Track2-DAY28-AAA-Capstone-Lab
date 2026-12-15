"""Runs inside the pipeline container against the live HTTP service and bucket."""
import json
import os
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import boto3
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


phase = sys.argv[1]
if phase == "init":
    s3.create_bucket(Bucket="lake")
    assert urlopen(url + "/health").status == 200
    step("bronze", "wrong", 401)
    step("silver", status=500)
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
    print("Snapshot and replay:", counts)
elif phase in ("insert", "update", "delete"):
    ingest(1)
    rows = [r for r in table("silver/accounts").to_pylist() if r["id"] == sys.argv[2]]
    if phase == "delete":
        assert not rows
    else:
        assert len(rows) == 1 and rows[0]["credit_vnd"] == int(sys.argv[3])
    print(phase, "OK")
elif phase == "quarantine":
    producer = Producer({"bootstrap.servers": "kafka:9092"})
    for value in [b"bad json", b'{"op":"c","after":null}', b'[]']:
        producer.produce("vin.crm.accounts", key=b'{"id":"C-99"}', value=value)
    assert producer.flush(10) == 0
    n = len(table("bronze/cdc"))
    assert step("bronze")["quarantined"] == 3
    assert step("bronze")["quarantined"] == 0
    assert len(table("bronze/cdc")) == n and len(objects("quarantine/")) == 3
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
    print("Quarantine, lineage and metrics OK")
