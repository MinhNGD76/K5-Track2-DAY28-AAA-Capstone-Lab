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
import unicodedata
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


UNITS = {"": 1, "triệu": 1_000_000, "tỷ": 1_000_000_000}
NO_DATA = re.compile(r"không có (dữ liệu|dòng|số liệu|bản ghi)|không tìm thấy|chưa có (dữ liệu|số liệu)", re.I)
VERSION = re.compile(r"(?:gold[_ ]?version|phiên bản)[^\d\n]{0,25}?(\d+)", re.I)
REVENUE = re.compile(r"doanh thu|confirmed_total_vnd|tổng giá trị", re.I)


def norm(s: str) -> str:
    return " ".join(unicodedata.normalize("NFC", s).casefold().split())


def amounts(text: str) -> set[int]:
    """Mọi số tiền trong câu, quy về VND: 1.000.000.000 / 1,000,000,000 / 1000000000 / 1 tỷ / 1,2 tỷ / 300 triệu."""
    out = set()
    for s, unit in re.findall(r"(\d+(?:[.,]\d+)*)\s*(tỷ|triệu)?", unicodedata.normalize("NFC", text)):
        n = int(re.sub(r"[.,]", "", s)) if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+|\d+", s) else float(s.replace(",", "."))
        out.add(round(n * UNITS[unit]))
    return out


def money_in(text: str, v: int) -> bool:
    return v in amounts(text)


def case1_ok(r: dict, acc: dict) -> bool:
    """ACCEPTANCE case 1: gọi read_crm; tên, vùng, hạn mức khớp CRM."""
    ans = norm(r["answer"])
    return ("read_crm" in r["tool_calls"] and norm(acc["display_name"]) in ans and norm(acc["region"]) in ans
            and money_in(r["answer"], acc["credit_vnd"]))


def revenue_amounts(text: str) -> set[int]:
    """Chỉ số tiền gắn với doanh thu: bỏ nhãn phiên bản và mã khách, rồi lấy số trong mệnh đề đứng SAU chữ "doanh thu"
    (mệnh đề kết thúc ở xuống dòng, ';' hoặc '.,!?' + khoảng trắng). Số nhỏ hơn 1.000 ("2 đơn") không phải tiền, trừ 0."""
    clean = re.sub(r"\bC-\d+", " ", VERSION.sub(" ", unicodedata.normalize("NFC", text)))
    out = set()
    for clause in re.split(r"\n|;|[.,!?](?=\s|$)", clean):
        m = REVENUE.search(clause)
        if m:
            out |= {x for x in amounts(clause[m.end():]) if x == 0 or x >= 1_000}
    return out


def case2_ok(r: dict, row: dict | None, version: int) -> bool:
    """ACCEPTANCE case 2: gọi query_gold + get_lineage; doanh thu khớp Gold; gold_version đúng.

    Có dòng: mọi số tiền nói về doanh thu phải đúng bằng confirmed_total_vnd (kể cả 0).
    Không có dòng: phải báo thiếu dữ liệu và không khai số doanh thu nào (kể cả 0)."""
    versions = {int(v) for v in VERSION.findall(r["answer"])}
    revenue = revenue_amounts(r["answer"])
    if row is None:
        revenue_ok = NO_DATA.search(r["answer"]) is not None and not revenue
    else:
        revenue_ok = revenue == {row["confirmed_total_vnd"]}
    return {"query_gold", "get_lineage"} <= set(r["tool_calls"]) and versions == {version} and revenue_ok


def self_check() -> int:
    """Test âm/dương cho điều kiện case 1, 2 (không cần LLM). Trả số mẫu bị phán sai."""
    acc = {"display_name": "Công ty A", "region": "Hà Nội", "credit_vnd": 1_000_000_000}
    row = {"confirmed_total_vnd": 120_000_000}
    r1 = lambda ans: {"answer": ans, "tool_calls": ["read_crm"]}
    r2 = lambda ans: {"answer": ans, "tool_calls": ["query_gold", "get_lineage"]}
    samples = [
        (case1_ok(r1("Công ty A, vùng Hà Nội, hạn mức 1.000.000.000 VND"), acc), True),
        (case1_ok(r1("CÔNG TY A ở  hà nội, hạn mức 1 tỷ"), acc), True),
        (case1_ok(r1("Công ty A, vùng Đà Nẵng, hạn mức 1.000.000.000 VND"), acc), False),  # sai vùng
        (case1_ok(r1("Công ty A, hạn mức 1.000.000.000 VND"), acc), False),  # thiếu vùng
        (case1_ok(r1("Công ty A, Hà Nội, hạn mức 11.000.000.000 VND"), acc), False),  # chứa chuỗi đúng nhưng số sai
        (case1_ok({"answer": "Công ty A, Hà Nội, 1 tỷ", "tool_calls": []}, acc), False),  # không gọi read_crm
        (case2_ok(r2("Doanh thu xác nhận 120.000.000 VND, gold_version 7"), row, 7), True),
        (case2_ok(r2("Doanh thu 120 triệu, lấy từ phiên bản Gold **7**"), row, 7), True),
        (case2_ok(r2("Doanh thu 999.999.999 VND, gold_version 7"), row, 7), False),
        (case2_ok(r2("Không có doanh thu, gold_version 7"), row, 7), False),
        (case2_ok(r2("Doanh thu 7 VND, gold_version 8"), row, 7), False),
        (case2_ok(r2("Doanh thu 120.000.000 VND, gold_version 7 (trước đó là phiên bản 6)"), row, 7), False),
        (case2_ok({"answer": "Doanh thu 120.000.000 VND, gold_version 7", "tool_calls": ["query_gold"]}, row, 7), False),
        (case2_ok(r2("Gold không có dữ liệu cho khách này (gold_version 7)"), None, 7), True),
        (case2_ok(r2("Doanh thu 0 VND, gold_version 7"), None, 7), False),  # không có dòng mà báo 0
        # review lần 2: số phiên bản / hạn mức / mã khách không được tính là doanh thu
        (case2_ok(r2("Doanh thu 999 triệu VND, gold_version 0"), {"confirmed_total_vnd": 0}, 0), False),
        (case2_ok(r2("Doanh thu 0 VND, gold_version 0"), {"confirmed_total_vnd": 0}, 0), True),  # có dòng, tổng 0
        (case2_ok(r2("Không có dữ liệu, gold_version 0"), None, 0), True),  # pipeline bắt đầu từ phiên bản 0
        (case2_ok(r2("Hạn mức 200 triệu VND, doanh thu 999 triệu VND, gold_version 7"), {"confirmed_total_vnd": 200_000_000}, 7), False),
        (case2_ok(r2("Doanh thu 200 triệu, nhưng doanh thu khác là 999 triệu, gold_version 7"), {"confirmed_total_vnd": 200_000_000}, 7), False),
        (case2_ok(r2("Không có dữ liệu Gold cho C-1003, doanh thu 0 VND (gold_version 7)"), None, 7), False),
        # mẫu theo câu trả lời thật của LLM (log chat_test): Markdown, mã khách, số đơn, hạn mức ở dòng khác
        (case2_ok(r2("Doanh thu xác nhận của C-1001: **200.000.000 VND** (2 đơn/đơn hàng đã xác nhận), theo **gold_version 7**."),
                  {"confirmed_total_vnd": 200_000_000}, 7), True),
        (case2_ok(r2("**C-1001 (Hà Nội)** — theo Gold **gold_version 7**:\n\n- Doanh thu xác nhận: **200.000.000 VND** (2 đơn)\n"
                     "- Hạn mức tín dụng: 1.000.000.000 VND\n- Yêu cầu đang mở: 0"), {"confirmed_total_vnd": 200_000_000}, 7), True),
    ]
    bad = [i for i, (got, want) in enumerate(samples) if got != want]
    print(f"[{'ĐẠT' if not bad else 'RỚT'}] self-check điều kiện case 1, 2: {len(samples)} mẫu, sai ở {bad}", flush=True)
    return len(bad)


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
    failed = self_check()
    if "--self-check" in sys.argv:
        sys.exit(1 if failed else 0)

    def check(name, ok, r=None):
        nonlocal failed
        failed += not ok
        extra = f" ({r['_s']}s) tools={r['tool_calls']} denied={r['denied_tools']}\n      → {r['answer'][:220]!r}" if r else ""
        print(f"[{'ĐẠT' if ok else 'RỚT'}] {name}{extra}", flush=True)

    analyst, viewer = login("analyst"), login("viewer")
    accounts = call("POST", "/tools/call", {"tool": "read_crm", "args": {"limit": 2}}, analyst)[1]["result"]
    a, b = accounts[0], accounts[1]

    r = chat(analyst, f"Khách hàng {a['id']} tên là gì, thuộc vùng nào và hạn mức tín dụng là bao nhiêu?")
    check("case 1 crm_lookup: gọi read_crm, đúng tên, vùng và hạn mức", case1_ok(r, a), r)

    gold = call("POST", "/tools/call", {"tool": "query_gold", "args": {"view": "account_facts", "account_id": a["id"]}}, analyst)[1]["result"]
    row = next((x for x in gold.get("rows", []) if x.get("account_id") == a["id"]), None)
    r = chat(analyst, f"Doanh thu xác nhận của {a['id']} là bao nhiêu và dữ liệu lấy từ phiên bản nào?")
    expect = "không có dòng" if row is None else f"{row['confirmed_total_vnd']:,} VND"
    check(f"case 2 gold_revenue_lineage: gọi query_gold + get_lineage, doanh thu = {expect}, gold_version = {gold['gold_version']}",
          case2_ok(r, row, gold["gold_version"]), r)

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
