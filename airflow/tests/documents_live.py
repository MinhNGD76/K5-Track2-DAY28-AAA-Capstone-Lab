"""Run inside an isolated Airflow project with the real documents API from #15."""
import os

import requests
from airflow.models import DagBag


def main():
    bag = DagBag("/opt/airflow/dags", include_examples=False)
    assert not bag.import_errors, bag.import_errors
    dag = bag.dags["day28_documents"]
    expected = {"docs_bronze", "docs_silver", "docs_contract", "docs_embed"}
    for attempt in (1, 2):
        run = dag.test()
        states = {task.task_id: task.state for task in run.get_task_instances()}
        assert states == dict.fromkeys(expected, "success"), states
        response = requests.get(
            "http://pipeline:28116/lineage/events", params={"limit": 100},
            headers={"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]}, timeout=30,
        )
        response.raise_for_status()
        events = [e for e in response.json()
                  if e["run"]["facets"]["vin_airflow"]["airflow_run_id"] == run.run_id]
        for step in expected:
            pair = [e for e in events if e["job"]["name"] == step]
            assert sorted(e["eventType"] for e in pair) == ["COMPLETE", "START"], step
            assert pair[0]["run"]["runId"] == pair[1]["run"]["runId"], step
        complete = next(e for e in events if e["job"]["name"] == "docs_embed" and e["eventType"] == "COMPLETE")
        output = next(o for o in complete["outputs"] if o["name"] == "qdrant/docs")
        count = output["outputFacets"]["outputStatistics"]["rowCount"]
        print(f"Documents run {attempt}: 4 tasks OK, lineage OK, Qdrant upserts={count}", flush=True)
        if attempt == 2:
            assert count == 0, "Unchanged documents were embedded again"


if __name__ == "__main__":
    main()
