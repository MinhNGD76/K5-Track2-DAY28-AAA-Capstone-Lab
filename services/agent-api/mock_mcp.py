"""MCP GIẢ LẬP cho phát triển agent-api khi chưa có LiteLLM /mcp (#18) và 3 MCP server (#16, #17).

Đóng vai LiteLLM: một endpoint /mcp, tool tên "<server>-<tool>", đọc JWT người dùng từ header
x-mcp-<server>-authorization và kiểm quyền lại (lớp 2). Dữ liệu là giả, chỉ để thử luồng; không dùng khi chấm.
Mọi tool trả structured output (outputSchema) để client giữ đúng kiểu: list 1 phần tử vẫn là list.
Chạy: python mock_mcp.py  (cổng 28199)
"""
from typing import Any

from mcp.server.fastmcp import Context, FastMCP

import auth

server = FastMCP("mock-litellm-mcp", host="0.0.0.0", port=28199, stateless_http=True)

ACCOUNTS = {
    "C-1001": {"id": "C-1001", "display_name": "Công ty TNHH Giả Lập An Bình", "region": "Hà Nội", "segment": "mid", "status": "active", "credit_vnd": 1_000_000_000},
    "C-1002": {"id": "C-1002", "display_name": "Công ty CP Giả Lập Biển Xanh", "region": "Đà Nẵng", "segment": "sme", "status": "active", "credit_vnd": 300_000_000},
}
ORDERS = [
    {"id": "O-5001", "account_id": "C-1001", "amount_vnd": 120_000_000, "status": "paid"},
    {"id": "O-5002", "account_id": "C-1001", "amount_vnd": 80_000_000, "status": "confirmed"},
    {"id": "O-5003", "account_id": "C-1001", "amount_vnd": 45_000_000, "status": "draft"},  # không tính vào Gold
]
GOLD_VERSION = 7  # khác 0 để test không khớp nhầm số 0 bất kỳ
LINEAGE = [
    {"step": "silver", "status": "completed", "rows_out": 5, "at": "2026-12-15T09:59:40Z"},
    {"step": "gold", "status": "completed", "gold_version": GOLD_VERSION, "rows_out": 2, "at": "2026-12-15T10:00:00Z"},
]
REQUESTS: dict[str, dict] = {}


def gold_row(a: dict) -> dict[str, Any]:
    """Cùng định nghĩa với pipeline (docs/CONVENTIONS.md): confirmed_total_vnd = tổng đơn confirmed + paid."""
    done = [o["amount_vnd"] for o in ORDERS if o["account_id"] == a["id"] and o["status"] in ("confirmed", "paid")]
    return {"account_id": a["id"], "region": a["region"], "credit_vnd": a["credit_vnd"], "confirmed_count": len(done),
            "confirmed_total_vnd": sum(done),
            "open_requests": sum(r["account_id"] == a["id"] and r["status"] == "submitted" for r in REQUESTS.values())}


def guard(ctx: Context, server_name: str, tool: str) -> dict[str, Any]:
    req = ctx.request_context.request
    raw = req.headers.get(f"x-mcp-{server_name}-authorization", "") if req else ""
    scheme, _, token = raw.partition(" ")
    if scheme.lower() != "bearer":
        raise PermissionError("Unauthorized: thiếu JWT người dùng")
    claims = auth.verify(token)
    if claims["role"] not in auth.TOOL_ROLES[tool]:
        raise PermissionError(f"Forbidden: vai trò {claims['role']} không được gọi {tool}")
    return claims


@server.tool(name="mcp_data-describe_dataset", structured_output=True)
def describe_dataset(ctx: Context, name: str | None = None) -> dict[str, Any]:
    """Mô tả các bảng dữ liệu (GIẢ LẬP)."""
    guard(ctx, "mcp_data", "describe_dataset")
    return {"datasets": ["crm.accounts", "erp.orders", "erp.credit_requests", "gold.account_facts"], "mock": True}


@server.tool(name="mcp_data-read_crm", structured_output=True)
def read_crm(ctx: Context, account_id: str | None = None, region: str | None = None, segment: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """Đọc khách hàng trong CRM (GIẢ LẬP)."""
    guard(ctx, "mcp_data", "read_crm")
    rows = [a for a in ACCOUNTS.values() if (not account_id or a["id"] == account_id)
            and (not region or a["region"] == region) and (not segment or a["segment"] == segment)]
    return rows[:limit]


@server.tool(name="mcp_data-read_erp", structured_output=True)
def read_erp(ctx: Context, account_id: str | None = None, kind: str = "orders", status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """Đọc đơn hàng hoặc yêu cầu hạn mức trong ERP (GIẢ LẬP)."""
    guard(ctx, "mcp_data", "read_erp")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:  # cùng giới hạn với mcp-data thật
        raise ValueError("limit phải là số nguyên từ 1 đến 100")
    src = ORDERS if kind == "orders" else list(reversed(REQUESTS.values()))  # mới nhất trước, như mcp-data
    return [r for r in src if (not account_id or r["account_id"] == account_id) and (not status or r["status"] == status)][:limit]


@server.tool(name="mcp_data-query_gold", structured_output=True)
def query_gold(ctx: Context, view: str = "account_facts", account_id: str | None = None) -> dict[str, Any]:
    """Đọc số liệu Gold (GIẢ LẬP)."""
    guard(ctx, "mcp_data", "query_gold")
    rows = [gold_row(a) for a in ACCOUNTS.values() if not account_id or a["id"] == account_id] if view == "account_facts" else []
    return {"gold_version": GOLD_VERSION, "rows": rows, "mock": True}


@server.tool(name="mcp_data-get_lineage", structured_output=True)
def get_lineage(ctx: Context, limit: int = 5) -> dict[str, Any]:
    """Sự kiện lineage gần nhất (GIẢ LẬP)."""
    guard(ctx, "mcp_data", "get_lineage")
    return {"events": LINEAGE[-limit:], "mock": True}


@server.tool(name="mcp_knowledge-search_documents", structured_output=True)
def search_documents(ctx: Context, query: str, top_k: int = 4, category: str | None = None) -> list[dict[str, Any]]:
    """Tìm tài liệu chính sách (GIẢ LẬP)."""
    guard(ctx, "mcp_knowledge", "search_documents")
    return [{"doc_id": "DOC-CREDIT-01", "title": "Trần hạn mức tín dụng theo phân khúc khách hàng", "score": 0.9, "mock": True}][:top_k]


@server.tool(name="mcp_knowledge-get_document", structured_output=True)
def get_document(ctx: Context, doc_id: str) -> dict[str, Any]:
    """Đọc một tài liệu theo mã (GIẢ LẬP)."""
    guard(ctx, "mcp_knowledge", "get_document")
    return {"doc_id": doc_id, "content": "(giả lập)", "mock": True}


@server.tool(name="mcp_actions-create_credit_request", structured_output=True)
def create_credit_request(ctx: Context, account_id: str, requested_vnd: int, reason: str, idempotency_key: str) -> dict[str, Any]:
    """Tạo yêu cầu nâng hạn mức, idempotent theo idempotency_key (GIẢ LẬP, lưu trong RAM)."""
    guard(ctx, "mcp_actions", "create_credit_request")
    # Cùng cấu trúc với mcp-actions thật: dòng ERP có `id`, phản hồi tạo có `request_id`.
    if idempotency_key in REQUESTS:
        old = REQUESTS[idempotency_key]
        return {"request_id": old["id"], "status": old["status"], "created": False, "idempotent_replay": True}
    row = {"id": f"R-{len(REQUESTS) + 1}", "account_id": account_id, "requested_vnd": requested_vnd,
           "reason": reason, "status": "submitted"}
    REQUESTS[idempotency_key] = row
    return {"request_id": row["id"], "status": row["status"], "created": True, "idempotent_replay": False}


if __name__ == "__main__":
    server.run(transport="streamable-http")
