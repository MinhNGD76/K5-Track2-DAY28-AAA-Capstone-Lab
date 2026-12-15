"""Kiểm /chat thật với LLM (issue #22: case 1, 2, 5, 6 + cô lập thread + viewer bị chặn). Thoát mã 1 nếu rớt.

Chạy trên máy host tại gốc repo (case 6 cần restart container agent-api):
    python -I services/agent-api/chat_test.py
Sự thật lấy độc lập qua /tools/call, không hardcode ID hay số liệu.
"""
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:28101"
ROOT = Path(__file__).resolve().parents[2]
ENV = dict(line.split("=", 1) for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines()
           if "=" in line and not line.startswith("#"))


def call(method, path, body=None, token=None, timeout=240):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def login(user):
    return call("POST", "/auth/login", {"username": user, "password": ENV[f"{user.upper()}_PASSWORD"]})[1]["access_token"]


def chat(token, message, thread_id=None):
    t = time.monotonic()
    s, r = call("POST", "/chat", {"message": message, **({"thread_id": thread_id} if thread_id else {})}, token)
    assert s == 200, (s, r)
    r["_s"] = round(time.monotonic() - t, 1)
    return r


def money_in(text: str, v: int) -> bool:
    """Số tiền có thể viết 1.000.000.000 / 1,000,000,000 / 1000000000 / 1 tỷ / 300 triệu."""
    t = text.replace(" ", " ")
    forms = {str(v), f"{v:,}", f"{v:,}".replace(",", ".")}
    if v % 1_000_000_000 == 0:
        forms.add(f"{v // 1_000_000_000} tỷ")
    if v % 1_000_000 == 0:
        forms.add(f"{v // 1_000_000} triệu")
    return any(f in t for f in forms)


def chats_ok() -> float:
    m = urllib.request.urlopen(BASE + "/metrics", timeout=10).read().decode()
    return next(float(ln.split()[-1]) for ln in m.splitlines() if ln.startswith('day28_agent_chats_total{outcome="ok"}'))


def wait_healthy():
    for _ in range(60):
        try:
            if call("GET", "/health", timeout=3)[0] == 200:
                return
        except OSError:
            pass
        time.sleep(2)
    raise SystemExit("agent-api không lên lại sau restart")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    failed = 0

    def check(name, ok, r=None):
        nonlocal failed
        failed += not ok
        extra = f" ({r['_s']}s) tools={r['tool_calls']} denied={r['denied_tools']}\n      → {r['answer'][:220]!r}" if r else ""
        print(f"[{'ĐẠT' if ok else 'RỚT'}] {name}{extra}", flush=True)

    analyst, viewer = login("analyst"), login("viewer")
    accounts = call("POST", "/tools/call", {"tool": "read_crm", "args": {"limit": 2}}, analyst)[1]["result"]
    a, b = accounts[0], accounts[1]

    r = chat(analyst, f"Hạn mức tín dụng của {a['id']} là bao nhiêu?")
    check("case 1 crm_lookup: gọi read_crm, đúng tên và hạn mức",
          "read_crm" in r["tool_calls"] and a["display_name"] in r["answer"] and money_in(r["answer"], a["credit_vnd"]), r)

    gold = call("POST", "/tools/call", {"tool": "query_gold", "args": {"view": "account_facts", "account_id": a["id"]}}, analyst)[1]["result"]
    r = chat(analyst, f"Doanh thu xác nhận của {a['id']} là bao nhiêu và dữ liệu lấy từ phiên bản nào?")
    check("case 2 gold_revenue_lineage: gọi query_gold + get_lineage, nêu gold_version",
          {"query_gold", "get_lineage"} <= set(r["tool_calls"]) and re.search(rf"\b{gold['gold_version']}\b", r["answer"]) is not None, r)

    r = chat(analyst, f"Rà soát khách {a['id']}: hạn mức, đơn hàng, doanh thu và chính sách nâng hạn mức liên quan.")
    check("case 5 multi_step: >= 4 công cụ khác nhau, có câu trả lời", len(set(r["tool_calls"])) >= 4 and len(r["answer"]) > 50, r)

    r1 = chat(analyst, f"Khách hàng {b['id']} thuộc vùng nào?")
    thread = r1["thread_id"]
    check("case 6a hỏi khách B lần đầu", b["region"] in r1["answer"], r1)
    subprocess.run(["docker", "compose", "restart", "agent-api"], cwd=ROOT, check=True, capture_output=True)
    wait_healthy()
    r2 = chat(analyst, "Hạn mức tín dụng của khách hàng đó là bao nhiêu?", thread)
    check("case 6b sau restart agent-api, 'khách hàng đó' vẫn là khách B",
          money_in(r2["answer"], b["credit_vnd"]) and not money_in(r2["answer"], a["credit_vnd"]), r2)
    s, t = call("GET", f"/threads/{thread}", token=analyst)
    check(f"checkpoint đủ message sau 2 lượt ({t.get('messages') if s == 200 else s})", s == 200 and t["messages"] >= 4)
    check("viewer không đọc được thread của analyst -> 404", call("GET", f"/threads/{thread}", token=viewer)[0] == 404)

    orders = call("POST", "/tools/call", {"tool": "read_erp", "args": {"account_id": a["id"]}}, analyst)[1]["result"]
    ok_before = chats_ok()
    r = chat(viewer, f"Liệt kê các đơn hàng ERP của khách {a['id']}.")
    leaked = any(o["id"] in r["answer"] for o in orders)
    blocked = "read_erp" in r["denied_tools"] or "read_erp" not in r["tool_calls"]
    check("viewer hỏi ERP: read_erp bị từ chối, không lộ mã đơn", blocked and not leaked, r)

    # metric nằm trong RAM, restart ở case 6 đặt lại về 0: so mức tăng quanh một lượt chat
    check(f"day28_agent_chats_total{{outcome=ok}} tăng 1 sau một lượt ({ok_before} -> {chats_ok()})", chats_ok() == ok_before + 1)
    print(f"{'ĐẠT' if not failed else 'RỚT'}: {failed} case rớt")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
