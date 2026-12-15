import hmac
import logging
import os
from threading import Lock
from uuid import uuid4

import duckdb

from fastapi import Depends, Query, FastAPI, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, Field

from bronze import bronze
from documents import docs_bronze, docs_contract, docs_embed, docs_silver
from lake import Lake
from silver import silver
from quality import ContractViolation, TABLES, contract
from publication import MANIFEST, gold, publish, update_metrics

app = FastAPI()
token = os.environ["PIPELINE_TOKEN"].encode()
if not token:
    raise RuntimeError("PIPELINE_TOKEN must be configured")
lake = Lake()
writer = Lock()
steps = Counter("day28_pipeline_steps", "Finished pipeline steps", ("step", "outcome"))


class StepRequest(BaseModel):
    airflow_run_id: str = Field(min_length=1, max_length=512)


def authorize(auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    if not auth or not hmac.compare_digest(token, auth.credentials.encode()):
        raise HTTPException(401, "Unauthorized", headers={"WWW-Authenticate": "Bearer"})


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    try:
        manifest = lake.get(MANIFEST)
        if manifest:
            update_metrics(manifest)
    except Exception:
        logging.warning("Cannot refresh publication metrics")
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


def execute(step, body):
    name = step.__name__
    run = str(uuid4())
    with writer:
        try:
            lake.lineage(name, run, body.airflow_run_id, "START", {})
            result, counts = step(lake)
            lake.lineage(name, run, body.airflow_run_id, "COMPLETE", counts)
        except Exception as exc:
            steps.labels(name, "error").inc()
            try:
                lake.lineage(name, run, body.airflow_run_id, "FAIL", {})
            except Exception:
                logging.exception("Cannot persist failure lineage")
            if isinstance(exc, ContractViolation):
                raise HTTPException(422, detail={"message": "Contract violation", "failed": exc.args[0]}) from None
            logging.exception("Step %s failed, run %s", name, run)
            raise HTTPException(500, detail={"step": name, "run_id": run}) from None
        steps.labels(name, "ok").inc()
        return result


@app.post("/steps/bronze", dependencies=[Depends(authorize)])
def run_bronze(body: StepRequest):
    return execute(bronze, body)


@app.post("/steps/silver", dependencies=[Depends(authorize)])
def run_silver(body: StepRequest):
    return execute(silver, body)


@app.post("/steps/contract", dependencies=[Depends(authorize)])
def check_contract(body: StepRequest):
    return execute(contract, body)


@app.post("/steps/gold", dependencies=[Depends(authorize)])
def build_gold(body: StepRequest):
    return execute(gold, body)


@app.post("/steps/publish", dependencies=[Depends(authorize)])
def publish_gold(body: StepRequest):
    return execute(publish, body)


# DAG tài liệu (#15): JSON chính sách -> Bronze -> Silver -> contract -> Qdrant `docs`. Xem documents.py.
@app.post("/steps/docs_bronze", dependencies=[Depends(authorize)])
def run_docs_bronze(body: StepRequest):
    return execute(docs_bronze, body)


@app.post("/steps/docs_silver", dependencies=[Depends(authorize)])
def run_docs_silver(body: StepRequest):
    return execute(docs_silver, body)


@app.post("/steps/docs_contract", dependencies=[Depends(authorize)])
def run_docs_contract(body: StepRequest):
    return execute(docs_contract, body)


@app.post("/steps/docs_embed", dependencies=[Depends(authorize)])
def run_docs_embed(body: StepRequest):
    return execute(docs_embed, body)


@app.get("/publication", dependencies=[Depends(authorize)])
def publication():
    manifest = lake.get(MANIFEST)
    if manifest is None:
        raise HTTPException(404, "No published Gold")
    return manifest


@app.get("/facts/{account_id}", dependencies=[Depends(authorize)])
def facts(account_id: str):
    version = publication()["gold_version"]
    rows = lake.delta("gold/account_facts", version).to_pyarrow_table(
        filters=[("account_id", "=", account_id)]).to_pylist()
    if not rows:
        raise HTTPException(404, "Unknown account")
    return {"gold_version": version, **rows[0]}


@app.get("/gold/account_facts", dependencies=[Depends(authorize)])
def account_facts(offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
                  gold_version: int | None = Query(None, ge=0)):
    """Read one stable page. Clients can pin the first page's version on subsequent calls."""
    manifest = publication()
    version = manifest["gold_version"]
    if gold_version is not None and gold_version != version:
        raise HTTPException(409, "Publication changed. Restart from the first page.")
    dataset = lake.delta("gold/account_facts", version).to_pyarrow_dataset()
    with duckdb.connect(config={"threads": 2}) as db:
        db.register("facts", dataset)
        page = db.execute("SELECT * FROM facts ORDER BY account_id LIMIT ? OFFSET ?",
                          [limit, offset]).fetch_arrow_table()
    return {"gold_version": version, "total": manifest["counts"]["gold/account_facts"],
            "rows": page.to_pylist()}


@app.get("/gold/region_summary", dependencies=[Depends(authorize)])
def regions():
    manifest = publication()
    delta = lake.delta("gold/region_summary", manifest["region_version"])
    return {"gold_version": manifest["gold_version"], "rows": delta.to_pyarrow_table().to_pylist()}


@app.get("/tables", dependencies=[Depends(authorize)])
def tables():
    from deltalake.exceptions import TableNotFoundError
    paths = ["bronze/cdc", *("silver/" + t for t in TABLES), "bronze/documents", "silver/documents",
             "gold/account_facts", "gold/region_summary"]
    result = {}
    for path in paths:
        try:
            delta = lake.delta(path)
        except TableNotFoundError:
            continue
        result[path] = {"version": delta.version(), "rows": delta.to_pyarrow_dataset().count_rows()}
    return result


@app.get("/lineage/events", dependencies=[Depends(authorize)])
def events(limit: int = Query(20, ge=1, le=100)):
    return lake.events(limit)
