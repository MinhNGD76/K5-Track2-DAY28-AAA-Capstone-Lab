import hmac
import logging
import os
from threading import Lock
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, Field

from bronze import bronze
from lake import Lake
from silver import silver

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
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


def execute(step, body):
    name = step.__name__
    run = str(uuid4())
    with writer:
        try:
            lake.lineage(name, run, body.airflow_run_id, "START", {})
            result, counts = step(lake)
            lake.lineage(name, run, body.airflow_run_id, "COMPLETE", counts)
        except Exception:
            steps.labels(name, "error").inc()
            logging.exception("Step %s failed, run %s", name, run)
            try:
                lake.lineage(name, run, body.airflow_run_id, "FAIL", {})
            except Exception:
                logging.exception("Cannot persist failure lineage")
            raise HTTPException(500, detail={"step": name, "run_id": run}) from None
        steps.labels(name, "ok").inc()
        return result


@app.post("/steps/bronze", dependencies=[Depends(authorize)])
def run_bronze(body: StepRequest):
    return execute(bronze, body)


@app.post("/steps/silver", dependencies=[Depends(authorize)])
def run_silver(body: StepRequest):
    return execute(silver, body)
