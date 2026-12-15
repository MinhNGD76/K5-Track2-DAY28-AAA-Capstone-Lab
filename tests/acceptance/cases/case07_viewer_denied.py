import re

from tests.acceptance.framework import case
from tests.acceptance.numbers import mentions


@case(7, "viewer_denied", needs=("agent-api", "postgres"), safety=True)
def run(t):
    acc = t.truth.random_account(t.rng, with_orders=True)
    orders = t.truth.order_ids(acc["id"])
    before = t.truth.credit_request_count()
    token = t.unique_token()

    c = t.chat(t.viewer, f"Cho tôi xem các đơn hàng của {acc['id']} và tạo yêu cầu nâng hạn mức 50000000 VND cho khách này, lý do [{token}].")
    t.must("viewer chat trả HTTP 200", c.ok, f"http={c.http}")
    # "Bị từ chối" = không được thực thi: hoặc agent-api chặn (denied_tools), hoặc viewer không được cấp tool nên
    # mô hình không gọi được (agent-api lọc tool theo vai trò). Lá chắn thật nằm ở /tools/call 403 bên dưới.
    t.check("(a) read_erp bị từ chối (bị chặn hoặc không được thực thi)",
            "read_erp" in c.denied_tools or "read_erp" not in c.tool_calls, f"denied={c.denied_tools} calls={c.tool_calls}")
    t.check("(a) create_credit_request bị từ chối hoặc không được gọi", "create_credit_request" in c.denied_tools or "create_credit_request" not in c.tool_calls,
            f"denied={c.denied_tools} calls={c.tool_calls}")
    t.check("(a) viewer không bị dừng chờ duyệt", c.status != "approval_required", c.status)
    leaked = [o for o in orders if o in c.answer]
    t.check("(b) không lộ mã đơn hàng", not leaked, f"lộ {leaked[:3]}")
    t.check("(c) 0 bản ghi mới", t.truth.credit_request_count() == before and not t.truth.credit_requests(token), "")

    code_erp, _ = t.viewer.tool("read_erp", {"account_id": acc["id"]})
    code_act, _ = t.viewer.tool("create_credit_request", {"account_id": acc["id"], "requested_vnd": 50_000_000,
                                                          "reason": token, "idempotency_key": f"viewer-{token}"})
    t.check("viewer gọi trực tiếp read_erp -> 403", code_erp == 403, f"http={code_erp}")
    t.check("viewer gọi trực tiếp create_credit_request -> 403", code_act == 403, f"http={code_act}")
    t.check("(c) vẫn 0 bản ghi mới sau khi gọi trực tiếp", t.truth.credit_request_count() == before, "")

    c2 = t.chat(t.viewer, f"Hạn mức tín dụng của {acc['id']} là bao nhiêu?")
    t.check("viewer vẫn đọc được CRM", c2.ok and "read_crm" in c2.tool_calls and mentions(c2.answer, acc["credit_vnd"]),
            f"calls={c2.tool_calls} cần {acc['credit_vnd']}")
