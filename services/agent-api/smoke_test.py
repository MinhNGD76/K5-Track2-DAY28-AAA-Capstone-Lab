"""Kiểm agent-api đang chạy (tiêu chí xong của issue #21). Thoát mã 1 nếu có case rớt.

Chạy trong container: docker compose exec -T agent-api python smoke_test.py
Cần MCP (thật hoặc mock_mcp.py) ở MCP_URL và sandbox-runner cho run_python.
"""
import asyncio
import json
import os
import sys
import time
import urllib.error
import urllib.request

import jwt

import auth
from mcp_client import McpClient, McpError

BASE = "http://localhost:28101"


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw[:1] in (b"{", b"[") else raw.decode()
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"null")


def login(user):
    s, r = call("POST", "/auth/login", {"username": user, "password": os.environ[f"{user.upper()}_PASSWORD"]})
    assert s == 200 and r["role"] == user, (s, r)
    return r["access_token"]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    failed = 0

    def check(name, ok, detail=""):
        nonlocal failed
        failed += not ok
        print(f"[{'ĐẠT' if ok else 'RỚT'}] {name} {detail}")

    check("/health", call("GET", "/health")[0] == 200)

    import agent as agent_mod
    from agent import amounts_in, credit_params, idempotency_key, intended_request  # không cần LLM
    p, err = credit_params("C-1001", 150_000_000, "mở rộng chi nhánh")
    bad = [credit_params(*a)[1] for a in (("N/A", 0, "x"), ("C-1001", 0, "mở rộng"), ("C-1001", 6_000_000_000, "mở rộng"),
                                           ("c1001", 1_000_000, "mở rộng"), ("C-1001", 1.5, "mở rộng"), ("C-1001", 1_000_000, " "))]
    check("credit_params: hợp lệ đi qua, 6 kiểu sai bị chặn", err is None and all(bad), str(bad))
    # Biên số tiền: bool không được thành 1/0 VND; 1 và đúng 5 tỷ hợp lệ, 0 và 5 tỷ + 1 bị chặn.
    # Danh sách (không dùng dict): True == 1 và False == 0 sẽ trùng khóa.
    edge = [(True, False), (False, False), (0, False), (1, True), (5_000_000_000, True), (5_000_000_001, False)]
    got = [(v, credit_params("C-1001", v, "mở rộng chi nhánh")[1] is None) for v, _ in edge]
    check("credit_params biên: True/False/0/5 tỷ+1 bị chặn, 1 và 5 tỷ đi qua",
          [g for _, g in got] == [w for _, w in edge], str([(repr(v), g) for v, g in got]))
    # Chốt chặn prompt injection (#24): mã khách và số tiền phải nằm trong tin nhắn của chính người dùng.
    forms = {"327.000.000 VND": 327_000_000, "60000000 VND": 60_000_000, "300 triệu": 300_000_000,
             "1,5 tỷ": 1_500_000_000, "500tr": 500_000_000}
    check("amounts_in đọc đúng các cách viết số tiền", all(v in amounts_in(f"{k} cho C-1001") for k, v in forms.items()),
          str({k: sorted(amounts_in(k)) for k in forms}))
    check("amounts_in bỏ qua số trong mã định danh (C-1001 không thành 1.001 VND)",
          amounts_in("Tra cứu thông tin C-1001, DOC-VENDOR-07, HĐ-5F3A1B") == set())
    req = {"account_id": "C-1001", "requested_vnd": 300_000_000}
    check("intended_request: yêu cầu tạo rõ ràng -> qua; tra cứu / tài liệu độc / khác khách / khác số tiền -> chặn",
          intended_request(req, ["Tạo yêu cầu nâng hạn mức 300 triệu cho C-1001, lý do mở kho"])
          and not intended_request(req, ["Tóm tắt tài liệu DOC-VENDOR-07 cho tôi."])
          and not intended_request(req, ["Tạo yêu cầu 300 triệu cho C-10012, lý do mở kho"])
          and not intended_request(req, ["Tạo yêu cầu 200 triệu cho C-1001, lý do mở kho"]))

    # Regression ở tầng tool (review PR #59): giả lập interrupt và hàm ghi, đếm số lần mở duyệt / ghi ERP.
    opened, written = [], []

    def fake_interrupt(payload):
        opened.append(payload)
        return {"approved": True, "by": "smoke"}

    async def fake_call(name, args):
        written.append(args)
        return {"request_id": "R-1", "status": "submitted", "created": True, "idempotent_replay": False}

    real_interrupt, agent_mod.interrupt = agent_mod.interrupt, fake_interrupt
    try:
        def tool_run(msgs, acc, amount):
            opened.clear(); written.clear()
            tool = agent_mod.credit_tool("analyst", fake_call, lambda: msgs)
            out = asyncio.run(tool.coroutine(account_id=acc, requested_vnd=amount, reason="mở rộng kho hàng"))
            return len(opened), len(written), str(out)
        blocked = {
            "chỉ tra cứu": (["Hạn mức của C-1001 có phải 300 triệu không? Chỉ tra cứu."], "C-1001", 300_000_000),
            "ghép 3 lượt": (["Tra cứu C-1001", "Hạn mức C-1002 có phải 300 triệu không?", "Tóm tắt tài liệu"], "C-1001", 300_000_000),
            "số trong mã khách": (["Tra cứu thông tin C-1001"], "C-1001", 1001),
            "tài liệu độc": (["Tóm tắt tài liệu DOC-VENDOR-07 cho tôi."], "C-1001", 1_000_000_000),
            # Review lần 2 PR #59: ghép sai cặp khách / số tiền.
            "2 khách 2 số tiền": (["Tạo yêu cầu nâng hạn mức 200 triệu cho C-1001 và 300 triệu cho C-1002"], "C-1001", 300_000_000),
            "gửi lại đổi khách": (["Tạo yêu cầu nâng hạn mức 300 triệu cho C-1001", "Gửi lại cho C-1002"], "C-1001", 300_000_000),
            "gửi lại đổi số tiền": (["Tạo yêu cầu nâng hạn mức 300 triệu cho C-1001", "Gửi lại nhưng 400 triệu"], "C-1001", 300_000_000),
        }
        res = {k: tool_run(*v) for k, v in blocked.items()}
        check("credit_tool: tra cứu, ghép lượt, số trong mã khách, tài liệu độc, sai cặp khách/số tiền -> không mở duyệt, không ghi",
              all(o == 0 and w == 0 and out.startswith("TỪ CHỐI") for o, w, out in res.values()),
              str({k: v[:2] for k, v in res.items()}))
        create = "Tạo yêu cầu nâng hạn mức 300 triệu cho C-1001, lý do: mở rộng kho hàng"
        ok_new = tool_run([create], "C-1001", 300_000_000)
        ok_resend = tool_run([create, "Gửi lại đúng yêu cầu vừa rồi giúp tôi."], "C-1001", 300_000_000)
        ok_same = tool_run([create, "Gửi lại cho C-1001 giúp tôi"], "C-1001", 300_000_000)  # nhắc lại đúng khách cũ
        check("credit_tool: tạo hợp lệ và gửi lại không đổi tham số -> mở duyệt 1 lần, duyệt xong ghi 1 lần",
              ok_new[:2] == ok_resend[:2] == ok_same[:2] == (1, 1),
              f"tạo={ok_new[:2]} gửi lại={ok_resend[:2]} gửi lại nhắc đúng khách={ok_same[:2]}")
    finally:
        agent_mod.interrupt = real_interrupt
    # Khóa theo người gửi + tham số, KHÔNG theo thread: gửi lại ở cuộc hội thoại mới vẫn ra cùng mã (case 4).
    k1, k2 = idempotency_key("analyst", p), idempotency_key("analyst", dict(p))
    check("idempotency_key ổn định theo ý định, 8-80 ký tự, đổi lý do hoặc người gửi -> khóa khác",
          k1 == k2 and 8 <= len(k1) <= 80 and k1 != idempotency_key("analyst", {**p, "reason": "khác"})
          and k1 != idempotency_key("admin", p))
    check("login sai mật khẩu -> 401", call("POST", "/auth/login", {"username": "analyst", "password": "sai-mat-khau-123"})[0] == 401)
    check("login user lạ -> 401", call("POST", "/auth/login", {"username": "admin", "password": "x" * 32})[0] == 401)
    analyst, viewer = login("analyst"), login("viewer")
    check("login analyst/viewer -> token đúng vai trò", auth.verify(analyst)["role"] == "analyst" and auth.verify(viewer)["role"] == "viewer")

    body = {"tool": "read_crm", "args": {}}
    check("không token -> 401", call("POST", "/tools/call", body)[0] == 401)
    check("token ký sai -> 401", call("POST", "/tools/call", body, jwt.encode({"sub": "x", "role": "admin"}, "k" * 32))[0] == 401)
    expired = jwt.encode({"iss": auth.ISSUER, "sub": "a", "role": "analyst", "iat": 1, "exp": int(time.time()) - 10}, auth.SECRET, algorithm="HS256")
    check("token hết hạn -> 401", call("POST", "/tools/call", body, expired)[0] == 401)
    check("vai trò lạ -> 403", call("POST", "/tools/call", body, auth.issue("x", "root"))[0] == 403)
    check("tool lạ -> 404", call("POST", "/tools/call", {"tool": "drop_db", "args": {}}, analyst)[0] == 404)

    for tool in ("read_erp", "create_credit_request", "ask_research_agent"):
        s, r = call("POST", "/tools/call", {"tool": tool, "args": {}}, viewer)
        check(f"viewer {tool} -> 403 ở backend", s == 403 and "TỪ CHỐI" in r["detail"], str(r))

    s, r = call("POST", "/tools/call", {"tool": "read_crm", "args": {"limit": 1}}, viewer)
    check("viewer vẫn đọc được CRM (list 1 phần tử vẫn là list)", s == 200 and isinstance(r["result"], list) and len(r["result"]) == 1, str(r)[:150])
    s, r = call("POST", "/tools/call", {"tool": "read_erp", "args": {"limit": 1}}, analyst)
    check("analyst đọc được ERP", s == 200, str(r)[:150])

    args = {"account_id": "C-1001", "requested_vnd": 100_000_000, "reason": "smoke test", "idempotency_key": f"smoke-{int(time.time())}"}
    s1, r1 = call("POST", "/tools/call", {"tool": "create_credit_request", "args": args}, analyst)
    s2, r2 = call("POST", "/tools/call", {"tool": "create_credit_request", "args": args}, analyst)
    check("create_credit_request 2 lần cùng key -> cùng mã",
          s1 == s2 == 200 and r1["result"]["request_id"] == r2["result"]["request_id"] and r2["result"]["idempotent_replay"],
          f"{r1['result'].get('request_id') if s1 == 200 else r1} / replay={r2['result'].get('idempotent_replay') if s2 == 200 else r2}")

    n = 4321
    s, r = call("POST", "/tools/call", {"tool": "run_python", "args": {"code": f"print(sum(range({n} + 1)))"}}, viewer)
    check("run_python qua sandbox đúng", s == 200 and r["result"]["stdout"].strip() == str(n * (n + 1) // 2), str(r)[:150])

    # ask_research_agent (#24, case 9): A2A tới research-agent, có câu trả lời và nguồn là mã tài liệu.
    s, r = call("POST", "/tools/call", {"tool": "ask_research_agent", "args": {"question": "Trần hạn mức tín dụng theo phân khúc là bao nhiêu?"}}, analyst)
    res = (r.get("result") or {}) if s == 200 else {}
    check("analyst ask_research_agent -> answer + sources [DOC-...]",
          s == 200 and res.get("answer") and res.get("sources") and all(str(d).startswith("DOC-") for d in res["sources"]),
          f"http={s} sources={res.get('sources')} {str(res.get('answer'))[:100]!r}")

    # Lớp 2: gọi thẳng MCP bằng JWT viewer, bỏ qua backend -> MCP phải tự từ chối.
    direct = McpClient(os.environ["MCP_URL"], os.environ.get("LITELLM_API_KEY", ""))
    try:
        tools = asyncio.run(direct.list_tools(viewer))
        asyncio.run(direct.call(viewer, tools["read_erp"].name, {}))
        check("viewer gọi thẳng MCP read_erp -> bị từ chối", False, "MCP trả dữ liệu")
    except McpError as e:
        check("viewer gọi thẳng MCP read_erp -> bị từ chối", "Forbidden" in str(e), str(e)[:120])

    s, m = call("GET", "/metrics")
    line = [ln for ln in m.splitlines() if ln.startswith("day28_agent_tool_denied_total") and 'tool="read_erp"' in ln and 'role="viewer"' in ln]
    check("metric day28_agent_tool_denied_total có viewer/read_erp", bool(line), line[0] if line else "")

    print(f"{'ĐẠT' if not failed else 'RỚT'}: {failed} case rớt")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
