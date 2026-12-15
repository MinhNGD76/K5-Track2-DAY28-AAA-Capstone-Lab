"""Kiểm tiêu chí xong của issue #19 bằng HTTP thật vào research-agent (A2A JSON-RPC).

Chạy trong container research-agent (có sẵn httpx, mcp, day28_auth, A2A_TOKEN, LITELLM_KEY_RESEARCH):
    docker compose exec research-agent python selftest.py
Cần stack agents chạy (litellm, mcp-knowledge, qdrant đã nạp tài liệu) và alias `llm` dùng được.
Không hardcode mã tài liệu hay con số: sự thật để đối chiếu là TOÀN VĂN các tài liệu được trích, đọc lại bằng
get_document qua LiteLLM /mcp. Token không in ra.
"""
import asyncio
import logging
import os
import re
import sys
import time
import warnings

warnings.filterwarnings("ignore")
logging.disable(logging.INFO)

import httpx  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamablehttp_client  # noqa: E402

from app import DOC_RE, LITELLM_URL, MCP_SERVER  # noqa: E402
from day28_auth import RESEARCH_TTL_S, issue, verify  # noqa: E402

BASE = os.environ.get("RESEARCH_URL", "http://127.0.0.1:28111")
QUESTION = "Trần hạn mức tín dụng theo từng phân khúc khách hàng là bao nhiêu?"
results: list[tuple[bool, str]] = []

_UNITS = {"tỷ": 10**9, "tỉ": 10**9, "triệu": 10**6}
_NUM = re.compile(r"(?<![\w.,])(\d{1,3}(?:\.\d{3})+|\d+(?:,\d+)?)(?:\s*(tỷ|tỉ|triệu)(?!\w))?", re.IGNORECASE)


def amounts(text: str) -> set[int]:
    """Số tiền kiểu Việt Nam: 400.000.000 | 2 tỷ | 1,5 tỷ | 400 triệu."""
    out = set()
    for m in _NUM.finditer(text):
        tok, unit = m.group(1), (m.group(2) or "").lower()
        val = float(tok.replace(".", "").replace(",", ".")) if "." in tok else float(tok.replace(",", "."))
        out.add(int(round(val * _UNITS.get(unit, 1))))
    return out


def check(ok: bool, msg: str) -> None:
    results.append((ok, msg))
    print(("PASS  " if ok else "FAIL  ") + msg, flush=True)


def rpc(method: str, params: dict, token: str | None, v10: bool = False) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if v10:
        headers["A2A-Version"] = "1.0"
    return httpx.post(f"{BASE}/", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                      headers=headers, timeout=180)


def send(question: str, v10: bool = False) -> tuple[dict, float]:
    """Gửi tác vụ (chờ tới trạng thái cuối). Trả (task dạng v0.3 hoặc 1.0, số giây)."""
    if v10:
        params = {"message": {"role": "ROLE_USER", "messageId": f"st-{time.time_ns()}", "parts": [{"text": question}]}}
    else:
        params = {"message": {"role": "user", "messageId": f"st-{time.time_ns()}", "kind": "message",
                              "parts": [{"kind": "text", "text": question}]}}
    t0 = time.perf_counter()
    r = rpc("SendMessage" if v10 else "message/send", params, os.environ["A2A_TOKEN"], v10)
    body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    res = body.get("result") or {}
    return (res.get("task", res) if v10 else res), time.perf_counter() - t0


def artifact(task: dict, name: str) -> list[dict]:
    return next((a.get("parts", []) for a in task.get("artifacts", []) if a.get("name") == name), [])


def state_text(task: dict) -> str:
    return " ".join(p.get("text", "") for p in task.get("status", {}).get("message", {}).get("parts", []))


async def get_document(doc_id: str) -> str:
    """Toàn văn tài liệu qua LiteLLM /mcp bằng chính quyền của research-agent (sự thật để đối chiếu)."""
    headers = {"x-litellm-api-key": f"Bearer {os.environ['LITELLM_KEY_RESEARCH']}",
               f"x-mcp-{MCP_SERVER}-authorization": f"Bearer {issue('selftest-research', 'research')}"}
    async with streamablehttp_client(f"{LITELLM_URL}/mcp/", headers=headers) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            res = await s.call_tool(f"{MCP_SERVER}-get_document", {"doc_id": doc_id})
    sc = res.structuredContent or {}
    sc = sc.get("result", sc)
    return "" if res.isError else f"{sc.get('title', '')} {sc.get('content', '')}"


def metric(name: str, outcome: str) -> float:
    text = httpx.get(f"{BASE}/metrics", timeout=10).text
    m = re.search(rf'^{name}{{outcome="{outcome}"}} ([0-9.e+]+)$', text, re.M)
    return float(m.group(1)) if m else -1.0


def main() -> int:
    print(f"# research-agent selftest — {time.strftime('%Y-%m-%dT%H:%M:%S%z')} — {BASE}")

    # 1. Agent card công khai
    r = httpx.get(f"{BASE}/.well-known/agent-card.json", timeout=10)
    card = r.json() if r.status_code == 200 else {}
    skills = [s.get("id") for s in card.get("skills", [])]
    check(r.status_code == 200 and card.get("name") == "research-agent",
          f"agent card công khai không cần token (HTTP {r.status_code}, name={card.get('name')})")
    check("policy-research" in skills and bool(card.get("url")) and bool(card.get("supportedInterfaces")),
          f"card có skill policy-research và url (skills={skills}, url={card.get('url')})")
    check(httpx.get(f"{BASE}/health", timeout=5).status_code == 200, "/health công khai")

    # 2. Bearer A2A_TOKEN
    empty = {"message": {"role": "user", "messageId": "x", "parts": [{"kind": "text", "text": "x"}]}}
    code_none = rpc("message/send", empty, None).status_code
    code_bad = rpc("message/send", empty, "sai-" + "0" * 28).status_code
    code_tasks = httpx.post(f"{BASE}/", json={"jsonrpc": "2.0", "id": 1, "method": "tasks/get",
                                              "params": {"id": "x"}}, timeout=10).status_code
    check(code_none == 401, f"gửi tác vụ không token -> 401 (HTTP {code_none})")
    check(code_bad == 401, f"token sai -> 401 (HTTP {code_bad})")
    check(code_tasks == 401, f"tasks/get không token -> 401 (HTTP {code_tasks})")

    # 3. Token research tự cấp: role research, ttl 120 s
    claims = verify(issue("research-agent", "research"))
    check(claims["role"] == "research" and claims["exp"] - claims["iat"] == RESEARCH_TTL_S == 120,
          f"JWT research-agent tự ký: role research, ttl {claims['exp'] - claims['iat']}s")

    done0, failed0 = metric("day28_a2a_tasks_total", "completed"), metric("day28_a2a_tasks_total", "failed")

    # 4. Câu hỏi trần hạn mức (A2A 0.3: message/send)
    task, secs = send(QUESTION)
    state = task.get("status", {}).get("state")
    check(state == "completed", f"tác vụ trần hạn mức -> completed ({state}, {secs:.1f}s) {state_text(task)[:120]}")
    answer = " ".join(p.get("text", "") for p in artifact(task, "answer"))
    src_parts = artifact(task, "sources")
    sources = (src_parts[0].get("data") or {}).get("sources", []) if src_parts else []
    cited = sorted(set(DOC_RE.findall(answer)))
    check(bool(answer) and bool(sources), f"có artifact answer và sources (sources={sources})")
    check(bool(cited) and set(cited) <= set(sources), f"câu trả lời trích [DOC-...] nằm trong sources (trích={cited})")
    history = [p.get("text", "") for m in task.get("history", []) if m.get("role") == "agent" for p in m.get("parts", [])]
    check(any("Đang tìm" in h for h in history) and any("Tìm thấy" in h for h in history),
          f"đi qua trạng thái working có thông điệp ({history[:2]})")

    truth = " ".join(asyncio.run(get_document(d)) for d in sources)
    big_truth = {v for v in amounts(truth) if v >= 100_000_000}
    big_ans = {v for v in amounts(answer) if v >= 100_000_000}
    check(len(big_ans & big_truth) >= 2 and big_ans <= big_truth,
          f"nêu >= 2 mức trần có trong tài liệu, không bịa số (đúng={sorted(big_ans & big_truth)}, "
          f"lạ={sorted(big_ans - big_truth)})")
    print("      answer: " + answer.replace("\n", " ")[:600])

    # 5. A2A 1.0 (SendMessage, header A2A-Version) và tasks/get đọc lại tác vụ
    t10, secs = send(QUESTION, v10=True)
    s10 = t10.get("status", {}).get("state")
    check(s10 == "TASK_STATE_COMPLETED" and {a.get("name") for a in t10.get("artifacts", [])} == {"answer", "sources"},
          f"A2A 1.0 SendMessage -> {s10} ({secs:.1f}s)")
    r = rpc("tasks/get", {"id": task.get("id")}, os.environ["A2A_TOKEN"])
    got = (r.json().get("result") or {}) if r.status_code == 200 else {}
    check(got.get("status", {}).get("state") == "completed", "tasks/get đọc lại tác vụ đã xong")

    # 6. Lỗi -> failed có thông điệp, không treo
    for q, why in (("   ", "câu hỏi rỗng"), ("x" * 1500, "câu hỏi quá dài")):
        t, secs = send(q)
        st = t.get("status", {}).get("state")
        check(st == "failed" and bool(state_text(t)) and secs < 10,
              f"{why} -> failed có thông điệp ({st}, {secs:.1f}s: {state_text(t)[:80]})")

    # 7. Metric
    done1, failed1 = metric("day28_a2a_tasks_total", "completed"), metric("day28_a2a_tasks_total", "failed")
    check(done1 - done0 == 2 and failed1 - failed0 == 2,
          f"day28_a2a_tasks_total: completed +{done1 - done0:.0f}, failed +{failed1 - failed0:.0f}")

    ok = sum(1 for p, _ in results if p)
    print(f"# {ok}/{len(results)} PASS")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
