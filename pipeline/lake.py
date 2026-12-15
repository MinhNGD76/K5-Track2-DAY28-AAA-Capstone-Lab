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

    def read(self, path, columns=None):
        try:
            delta = DeltaTable("s3://lake/" + path, storage_options=self.options)
        except TableNotFoundError:
            return None
        return delta.to_pyarrow_table(columns=columns)

    def write(self, path, rows, mode):
        write_deltalake("s3://lake/" + path, rows, mode=mode, storage_options=self.options)

    def put(self, path, value):
        self.s3.put_object(Bucket="lake", Key=path, Body=json.dumps(value).encode(),
                           ContentType="application/json")

    def skipped_offsets(self):
        try:
            return json.load(self.s3.get_object(Bucket="lake", Key="checkpoints/skipped.json")["Body"])
        except self.s3.exceptions.NoSuchKey:
            return {}

    def lineage(self, step, run, airflow_id, state, counts):
        now = datetime.now(timezone.utc)
        namespace = "s3://lake"
        inputs = ([("kafka://kafka:9092", t) for t in TOPICS] if step == "bronze"
                  else [(namespace, "bronze/cdc")])
        event = {
            "eventType": state, "eventTime": now.isoformat(),
            "producer": "urn:vin-day28:pipeline",
            "schemaURL": "https://openlineage.io/spec/2-0-2/OpenLineage.json#/definitions/RunEvent",
            "job": {"namespace": "vin-day28", "name": step},
            "run": {"runId": run, "facets": {"vin_airflow": {
                "_producer": "urn:vin-day28:pipeline", "_schemaURL": "urn:vin-day28:airflow:v1",
                "airflow_run_id": airflow_id}}},
            "inputs": [{"namespace": ns, "name": name} for ns, name in inputs],
            "outputs": [{"namespace": namespace, "name": name, "outputFacets": {
                "outputStatistics": {
                    "_producer": "urn:vin-day28:pipeline",
                    "_schemaURL": "https://openlineage.io/spec/facets/1-0-2/OutputStatisticsOutputDatasetFacet.json",
                    "rowCount": n}}} for name, n in counts.items()],
        }
        self.put(f"lineage/{now:%Y%m%d}/{run}-{state}.json", event)


TOPICS = {"vin.crm.accounts": "C", "vin.erp.orders": "O", "vin.erp.credit_requests": "R"}
