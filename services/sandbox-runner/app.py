"""sandbox-runner: chạy Python lạ trong container tạm, không mạng (issue #20, API-SPEC mục sandbox-runner)."""
import hmac
import os
import threading
import time

import docker
from docker.types import LogConfig
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, ConfigDict, Field

# Cố định trong code: người gọi không chọn được image, mount, mạng.
IMAGE = "python:3.12-slim"
TIMEOUT_S = 10
LABEL = "day28.sandbox"
STDOUT_MAX, STDERR_MAX = 4000, 2000
MAX_PARALLEL = 4

TOKEN = os.environ.get("SANDBOX_TOKEN", "")
if len(TOKEN) < 24:
    raise SystemExit("SANDBOX_TOKEN thiếu hoặc ngắn hơn 24 ký tự")

RUNS = Counter("day28_sandbox_runs_total", "Số lần chạy sandbox theo kết quả", ["outcome"])
for _o in ("ok", "error", "timeout", "oom"):
    RUNS.labels(_o)

client = docker.from_env()
RUNTIME = "runsc" if "runsc" in (client.info().get("Runtimes") or {}) else "runc"
_slots = threading.BoundedSemaphore(MAX_PARALLEL)

app = FastAPI(title="sandbox-runner")


@app.on_event("startup")
def _startup():
    # Dọn container sót lại nếu lần trước runner chết giữa chừng; kéo sẵn image để lần chạy đầu không chậm.
    for c in client.containers.list(all=True, filters={"label": LABEL}):
        c.remove(force=True)
    try:
        client.images.get(IMAGE)
    except docker.errors.ImageNotFound:
        client.images.pull(IMAGE)


def require_token(authorization: str = Header(default="")):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not hmac.compare_digest(token.encode(), TOKEN.encode()):
        raise HTTPException(401, "token không hợp lệ")


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # trường lạ (image, mounts, network...) -> 422
    code: str = Field(min_length=1, max_length=8000)


def run_code(code: str) -> dict:
    if not _slots.acquire(timeout=15):
        raise HTTPException(503, "sandbox đang bận, thử lại sau")
    started = time.monotonic()
    c = None
    try:
        c = client.containers.create(
            IMAGE,
            command=["python", "-I", "-c", code],
            labels={LABEL: "1"},
            runtime=RUNTIME,
            user="65534:65534",
            working_dir="/tmp",
            environment={"HOME": "/tmp"},
            network_mode="none",
            read_only=True,
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m"},
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
            pids_limit=64,
            mem_limit="128m",
            memswap_limit="128m",
            nano_cpus=500_000_000,
            ipc_mode="none",
            log_config=LogConfig(type="json-file", config={"max-size": "1m", "max-file": "1"}),
        )
        c.start()
        timed_out = False
        try:
            exit_code = c.wait(timeout=TIMEOUT_S)["StatusCode"]
        except Exception:  # requests ReadTimeout/ConnectionError khi quá hạn
            timed_out = True
            c.kill()
            exit_code = 137
        c.reload()
        stdout = c.logs(stdout=True, stderr=False).decode("utf-8", "replace")[:STDOUT_MAX]
        # Giữ phần ĐUÔI stderr: dòng lỗi thật của traceback nằm ở cuối.
        stderr = c.logs(stdout=False, stderr=True).decode("utf-8", "replace")[-STDERR_MAX:]
        oom = bool(c.attrs["State"].get("OOMKilled"))
        result = {
            "exit_code": exit_code,
            "timed_out": timed_out,
            "stdout": stdout,
            "stderr": stderr,
            "oom_killed": oom,
            "runtime": c.attrs["HostConfig"].get("Runtime") or RUNTIME,
            "seconds": round(time.monotonic() - started, 3),
        }
        RUNS.labels("timeout" if timed_out else "oom" if oom else "ok" if exit_code == 0 else "error").inc()
        return result
    except docker.errors.DockerException as e:
        RUNS.labels("error").inc()
        raise HTTPException(503, f"không tạo được sandbox: {type(e).__name__}")
    finally:
        if c is not None:
            try:
                c.remove(force=True)
            except docker.errors.DockerException:
                pass  # lần khởi động sau sẽ dọn theo nhãn
        _slots.release()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/run", dependencies=[Depends(require_token)])
def run(req: RunRequest):
    return run_code(req.code)


@app.get("/probe", dependencies=[Depends(require_token)])
def probe():
    r = run_code("import platform; print(platform.release())")
    return {"kernel": r["stdout"].strip(), "runtime": r["runtime"]}
