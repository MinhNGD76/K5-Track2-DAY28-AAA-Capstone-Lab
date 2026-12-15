"""HTTP orchestration only. Payloads and checkpoints stay in the pipeline."""
import os
from datetime import datetime, timedelta, timezone

import requests
from airflow import DAG
from airflow.exceptions import AirflowException, AirflowFailException
from airflow.operators.python import PythonOperator, ShortCircuitOperator

DEFAULTS = {
    "start_date": datetime(2025, 1, 1, tzinfo=timezone.utc),
    "catchup": False,
    "max_active_runs": 1,
    "default_args": {"retries": 2, "retry_delay": timedelta(seconds=15),
                     "execution_timeout": timedelta(minutes=3)},
}


def call_step(step, run_id):
    try:
        response = requests.post(
            f"http://pipeline:28116/steps/{step}",
            headers={"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]},
            json={"airflow_run_id": run_id},
            timeout=(5, 120),
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise AirflowException(f"{step}: {type(exc).__name__}") from exc
    if response.status_code == 422:
        raise AirflowFailException(f"{step}: HTTP 422, check the contract report")
    if not 200 <= response.status_code < 300:
        raise AirflowException(f"{step}: HTTP {response.status_code}")
    if step == "bronze":
        changed = response.json().get("changed")
        if type(changed) is not bool:
            raise AirflowException("bronze: expected a boolean changed flag")
        return changed


def task(name, step):
    operator = ShortCircuitOperator if step == "bronze" else PythonOperator
    return operator(task_id=name, python_callable=call_step, op_args=[step],
                    do_xcom_push=False, show_return_value_in_logs=False)


with DAG("day28_data", schedule="* * * * *", **DEFAULTS) as data:
    bronze = task("cdc_to_bronze", "bronze")
    silver = task("bronze_to_silver", "silver")
    contract = task("contract_check", "contract")
    gold = task("silver_to_gold", "gold")
    publish = task("publish", "publish")
    bronze >> silver >> contract >> gold >> publish

with DAG("day28_documents", schedule="*/10 * * * *", **DEFAULTS) as documents:
    raw = task("docs_bronze", "docs_bronze")
    clean = task("docs_silver", "docs_silver")
    validate = task("docs_contract", "docs_contract")
    embed = task("docs_embed", "docs_embed")
    raw >> clean >> validate >> embed
