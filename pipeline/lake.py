"""One writer per lake. State is stored in MinIO, never on the API container."""
import json
import os
from datetime import datetime, timezone

import boto3
from deltalake import DeltaTable, write_deltalake
from deltalake.exceptions import TableNotFoundError


class Lake:
    def __init__(self):
        endpoint = os.getenv("MINIO_ENDPOINT", "http://minio:9000")
        user = os.environ["MINIO_ROOT_USER"]
        password = os.environ["MINIO_ROOT_PASSWORD"]
        self.s3 = boto3.client("s3", endpoint_url=endpoint, region_name="us-east-1",
                               aws_access_key_id=user, aws_secret_access_key=password)
        self.options = dict(AWS_ENDPOINT_URL=endpoint, AWS_ALLOW_HTTP="true",
                            AWS_ACCESS_KEY_ID=user, AWS_SECRET_ACCESS_KEY=password,
                            AWS_REGION="us-east-1", AWS_S3_ALLOW_UNSAFE_RENAME="true")

    def delta(self, path, version=None):
        return DeltaTable("s3://lake/" + path, version=version, storage_options=self.options)

    def get(self, path):
        try:
            return json.load(self.s3.get_object(Bucket="lake", Key=path)["Body"])
        except self.s3.exceptions.NoSuchKey:
            return None

    def events(self, limit):
        pages = self.s3.get_paginator("list_objects_v2").paginate(Bucket="lake", Prefix="lineage/")
        files = [o for page in pages for o in page.get("Contents", []) if o["Key"].endswith(".json")]
        files.sort(key=lambda o: o["LastModified"], reverse=True)
        # Object storage timestamps can tie within one second.
        if len(files) > limit:
            cutoff = files[limit - 1]["LastModified"]
            files = [o for o in files if o["LastModified"] >= cutoff]
        events = [self.get(o["Key"]) for o in files]
        return sorted(events, key=lambda e: e["eventTime"], reverse=True)[:limit]

    def read(self, path, columns=None):
        try:
            delta = self.delta(path)
        except TableNotFoundError:
            return None
        return delta.to_pyarrow_table(columns=columns)

    def write(self, path, rows, mode):
        write_deltalake("s3://lake/" + path, rows, mode=mode, storage_options=self.options)

    def put(self, path, value):
        self.s3.put_object(Bucket="lake", Key=path, Body=json.dumps(value).encode(),
                           ContentType="application/json")

    def skipped_offsets(self):
        return self.get("checkpoints/skipped.json") or {}

    def lineage(self, step, run, airflow_id, state, counts):
        now = datetime.now(timezone.utc)
        namespace = "s3://lake"
        silver = [(namespace, "silver/" + t.split(".")[-1]) for t in TOPICS]
        inputs = {
            "bronze": [("kafka://kafka:9092", t) for t in TOPICS],
            "silver": [(namespace, "bronze/cdc")],
            "contract": silver,
            "gold": silver,
            "publish": [(namespace, "gold/account_facts"), (namespace, "gold/region_summary")],
            # DAG tài liệu (#15, documents.py)
            "docs_bronze": [("file", "/app/data/documents/policies.json")],
            "docs_silver": [(namespace, "bronze/documents")],
            "docs_contract": [(namespace, "silver/documents")],
            "docs_embed": [(namespace, "silver/documents")],
        }[step]
        output_ns = {"serving.": "postgresql://postgres/capstone", "qdrant/": "qdrant://qdrant:6333"}
        event = {
            "eventType": state, "eventTime": now.isoformat(),
            "producer": "urn:vin-day28:pipeline",
            "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/definitions/RunEvent",
            "job": {"namespace": "vin-day28", "name": step},
            "run": {"runId": run, "facets": {"vin_airflow": {
                "_producer": "urn:vin-day28:pipeline", "_schemaURL": "urn:vin-day28:airflow:v1",
                "airflow_run_id": airflow_id}}},
            "inputs": [{"namespace": ns, "name": name} for ns, name in inputs],
            "outputs": [{"namespace": next((ns for p, ns in output_ns.items() if name.startswith(p)), namespace),
                         "name": name, "outputFacets": {
                "outputStatistics": {
                    "_producer": "urn:vin-day28:pipeline",
                    "_schemaURL": "https://openlineage.io/spec/facets/1-0-2/OutputStatisticsOutputDatasetFacet.json",
                    "rowCount": n}}} for name, n in counts.items()],
        }
        self.put(f"lineage/{now:%Y%m%d}/{run}-{state}.json", event)


TOPICS = {"vin.crm.accounts": "C", "vin.erp.orders": "O", "vin.erp.credit_requests": "R"}
