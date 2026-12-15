"""Kiểm sau mỗi lần chạy (ACCEPTANCE.md, mục Bổ sung): trace Langfuse theo sessionId, log không chứa khóa."""
import subprocess
import time

from tests.acceptance.api import request
from tests.acceptance.config import ROOT
from tests.acceptance.framework import Check, Result


def check_langfuse(ctx, sessions, since) -> Result:
    res = Result(0, "langfuse_traces", False)
    pk, sk = ctx.cfg.get("LANGFUSE_INIT_PROJECT_PUBLIC_KEY"), ctx.cfg.get("LANGFUSE_INIT_PROJECT_SECRET_KEY")
    code, _ = request("GET", f"{ctx.cfg.langfuse_url}/api/public/health", timeout=5)
    if code != 200 or not (pk and sk):
        res.status = "SKIP"
        res.note = "Langfuse không chạy (máy lite? dùng --no-langfuse)" if code != 200 else "thiếu LANGFUSE_INIT_PROJECT_*_KEY trong .env"
        return res
    sids = sorted({f"{sub}:{tid}" for sub, tid in sessions})
    if not sids:
        res.status, res.note = "SKIP", "không có phiên chat nào để kiểm"
        return res
    pending, deadline = set(sids), time.time() + 90      # Langfuse ghi trace bất đồng bộ
    names = {}
    while pending and time.time() < deadline:
        for sid in list(pending):
            code, body = request("GET", f"{ctx.cfg.langfuse_url}/api/public/traces?sessionId={sid}&limit=20", basic=(pk, sk), timeout=15)
            if code == 200 and isinstance(body, dict) and body.get("data"):
                names[sid] = {t.get("name") for t in body["data"]}
                pending.discard(sid)
        if pending:
            time.sleep(5)
    for sid in sids:
        res.checks.append(Check(f"trace agent-chat cho session {sid}", "agent-chat" in names.get(sid, set()),
                                "không thấy trace" if sid not in names else f"tên trace: {sorted(n for n in names[sid] if n)}"))
    res.status = "PASS" if all(c.ok for c in res.checks) else "FAIL"
    return res


def check_logs(ctx, since) -> Result:
    res = Result(0, "log_khong_chua_khoa", False)
    r = subprocess.run(["docker", "compose", "logs", "--no-color", "--since", since, "agent-api", "litellm"],
                       cwd=ROOT, capture_output=True, text=True, timeout=120)
    if r.returncode != 0 and not r.stdout:
        res.status, res.note = "ERROR", "không đọc được log: " + r.stderr[-200:]
        return res
    text = r.stdout + r.stderr
    leaked = sorted(name for name, val in ctx.cfg.secrets().items() if val in text)
    res.checks.append(Check("log agent-api và litellm không chứa giá trị bí mật", not leaked, "lộ: " + ", ".join(leaked) if leaked else f"{len(text)} byte đã quét"))
    res.status = "PASS" if not leaked else "FAIL"
    return res
