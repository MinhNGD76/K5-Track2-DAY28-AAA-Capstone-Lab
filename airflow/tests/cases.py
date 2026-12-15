"""Run in the Airflow image, with metadata persisted in the test Postgres."""
import os
import sys
from unittest.mock import patch

from airflow.exceptions import AirflowException, AirflowFailException
from airflow.models import DagBag
from airflow.configuration import conf
from requests import Response

case = sys.argv[1]
assert case in {"publish", "idle", "invalid", "repair"}, repr(case)
bag = DagBag("/opt/airflow/dags", include_examples=False)
assert not bag.import_errors, bag.import_errors
data = bag.dags["day28_data"]
docs = bag.dags["day28_documents"]
assert conf.get("core", "executor") == "LocalExecutor"
assert conf.get("database", "sql_alchemy_conn").endswith("/airflow")
for dag, schedule, names in [
    (data, "* * * * *", ["cdc_to_bronze", "bronze_to_silver", "contract_check", "silver_to_gold", "publish"]),
    (docs, "*/10 * * * *", ["docs_bronze", "docs_silver", "docs_contract", "docs_embed"]),
]:
    assert dag.schedule_interval == schedule and dag.max_active_runs == 1
    assert set(dag.task_ids) == set(names)
    for i, name in enumerate(names):
        task = dag.get_task(name)
        assert task.retries == 2
        assert task.downstream_task_ids == set(names[i + 1:i + 2])


def run(dag):
    result = dag.test()
    states = {ti.task_id: ti.state for ti in result.get_task_instances()}
    print("DAG RESULT", case, dag.dag_id, states, flush=True)
    return states


if case == "publish":
    calls = []

    def fake_step(url, **kwargs):
        assert kwargs["headers"]["Authorization"] == "Bearer " + os.environ["PIPELINE_TOKEN"]
        assert list(kwargs["json"]) == ["airflow_run_id"]
        calls.append(url.rsplit("/", 1)[-1])
        response = Response()
        response.status_code = 200
        response._content = b'{"changed":true}'
        return response

    with patch("requests.post", side_effect=fake_step):
        assert set(run(docs).values()) == {"success"}
    assert calls == ["docs_bronze", "docs_silver", "docs_contract", "docs_embed"]
    error = Response()
    error.status_code = 503
    with patch("requests.post", return_value=error):
        try:
            docs.tasks[0].python_callable("docs_bronze", run_id="retry")
        except AirflowFailException:
            raise AssertionError("503 must be retryable")
        except AirflowException:
            pass
        else:
            raise AssertionError("Expected a retryable failure")

states = run(data)
if case == "idle":
    assert states.pop("cdc_to_bronze") == "success" and set(states.values()) == {"skipped"}
elif case == "invalid":
    assert states["contract_check"] == "failed"
    assert states["silver_to_gold"] == states["publish"] == "upstream_failed"
else:
    assert set(states.values()) == {"success"}
