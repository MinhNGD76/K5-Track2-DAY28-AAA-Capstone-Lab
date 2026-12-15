"""mcp-data: MCP server CHỈ ĐỌC dữ liệu CRM/ERP (Postgres) và Gold (API pipeline). Issue #16.

- Streamable HTTP tại /mcp, cổng 28112; /health và /metrics công khai (CONVENTIONS mục 5).
- Mỗi tool tự verify JWT người dùng lấy từ HEADER của request MCP (không từ tham số tool), rồi kiểm
  TOOL_ROLES bằng module dùng chung day28_auth: không tin agent-api hay LiteLLM.
  Header: `Authorization: Bearer <jwt>` (gọi thẳng, hoặc LiteLLM chuyển tiếp từ `x-mcp-mcp_data-authorization`,
  xem litellm/README.md); khi gọi thẳng cũng nhận `x-mcp-mcp_data-authorization` hoặc `x-mcp-mcp-data-authorization`.
- CRM/ERP đọc bằng vai trò `agent_app` trong giao dịch read-only. Gold qua API pipeline; mọi kết quả
  từ Gold kèm `gold_version`.
- Tên tool là tên ngắn; LiteLLM tự thêm tiền tố `mcp-data-` khi gom server.
"""
import os
import re
import time
from typing import Any

import httpx
import psycopg
from mcp.server.fastmcp import Context, FastMCP
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from psycopg.rows import dict_row
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from day28_auth import ROLES, TOOL_ROLES, Forbidden, InvalidToken, is_role, issue, require_tool, verify

SERVER = "mcp-data"
PORT = int(os.environ.get("MCP_DATA_PORT", "28112"))
TOOLS = ("describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage")
PIPELINE_URL = os.environ.get("PIPELINE_URL", "http://pipeline:28116").rstrip("/")
PIPELINE_TIMEOUT_S = float(os.environ.get("PIPELINE_TIMEOUT_S", "10"))
DB_DSN = (
    f"host={os.environ.get('PGHOST', 'postgres')} port={os.environ.get('PGPORT', '5432')} "
    f"dbname={os.environ.get('PGDATABASE', 'capstone')} user={os.environ.get('PGUSER', 'agent_app')} "
    "connect_timeout=5 options='-c default_transaction_read_only=on -c statement_timeout=5000'"
)

# ---------------------------------------------------------------- metrics
CALLS = Counter("day28_mcp_tool_calls_total", "Lời gọi tool MCP", ["server", "tool", "outcome"])
DENIED = Counter("day28_mcp_tool_denied_total", "Lời gọi tool MCP bị từ chối vì thiếu quyền", ["server", "tool", "role"])
SECONDS = Histogram("day28_mcp_tool_seconds", "Thời gian xử lý tool MCP", ["server", "tool"])
OUTCOMES = ("ok", "denied", "unauthorized", "invalid", "error")
for _t in TOOLS:  # khởi tạo sẵn mọi tổ hợp nhãn bằng 0 (CONVENTIONS mục 5)
    for _o in OUTCOMES:
        CALLS.labels(SERVER, _t, _o)
    for _r in sorted(ROLES):
        if _r not in TOOL_ROLES[_t]:
            DENIED.labels(SERVER, _t, _r)


class Unauthorized(Exception):
    pass


class InvalidArgument(ValueError):
    pass


# ---------------------------------------------------------------- auth + bọc tool
def _bearer(ctx: Context) -> str:
    req = ctx.request_context.request
    headers = req.headers if req is not None else {}
    # Authorization: gọi thẳng hoặc LiteLLM chuyển tiếp. x-mcp-<server>-authorization: client gọi thẳng dùng cùng
    # header như khi gọi qua LiteLLM; nhận cả tên gạch dưới (tên server trên LiteLLM, vd mcp_data) lẫn gạch ngang.
    for name in ("authorization", f"x-mcp-{SERVER.replace('-', '_')}-authorization", f"x-mcp-{SERVER}-authorization"):
        scheme, _, token = headers.get(name, "").partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            return token.strip()
    raise Unauthorized("Unauthorized: thiếu JWT người dùng trong header Authorization")


def guarded(tool: str, ctx: Context, fn, *args):
    """Verify JWT từ header -> kiểm quyền -> chạy fn; đếm metric theo kết quả. Lỗi trả về dạng isError của MCP."""
    start = time.perf_counter()
    try:
        try:
            claims = verify(_bearer(ctx))
        except InvalidToken as e:
            raise Unauthorized(f"Unauthorized: JWT không hợp lệ ({e})") from e
        role = claims["role"]
        try:
            require_tool(role, tool)
        except Forbidden:
            if is_role(role):
                DENIED.labels(SERVER, tool, role).inc()
            raise Forbidden(f"Forbidden: vai trò {role} không được gọi {tool}") from None
        result = fn(*args)
        CALLS.labels(SERVER, tool, "ok").inc()
        return result
    except Unauthorized:
        CALLS.labels(SERVER, tool, "unauthorized").inc()
        raise
    except Forbidden:
        CALLS.labels(SERVER, tool, "denied").inc()
        raise
    except InvalidArgument:
        CALLS.labels(SERVER, tool, "invalid").inc()
        raise
    except Exception:
        CALLS.labels(SERVER, tool, "error").inc()
        raise
    finally:
        SECONDS.labels(SERVER, tool).observe(time.perf_counter() - start)


# ---------------------------------------------------------------- kiểm tham số
ACCOUNT_RE = re.compile(r"^C-[0-9]{1,12}$")
SEGMENTS = ("sme", "mid", "enterprise")
ERP_STATUS = {"orders": ("draft", "confirmed", "paid"), "credit_requests": ("submitted", "approved", "rejected")}
GOLD_VIEWS = ("account_facts", "region_summary")


def _account(account_id: str | None) -> str | None:
    if account_id is None or account_id == "":
        return None
    if not isinstance(account_id, str) or not ACCOUNT_RE.match(account_id.strip()):
        raise InvalidArgument("account_id phải có dạng C-<số>, ví dụ C-1001")
    return account_id.strip()


def _limit(limit: int, lo: int = 1, hi: int = 100) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not lo <= limit <= hi:
        raise InvalidArgument(f"limit phải là số nguyên từ {lo} đến {hi}")
    return limit


def _text(value: str | None, name: str, max_len: int = 64) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value.strip()) == 0 or len(value) > max_len:
        raise InvalidArgument(f"{name} phải là chuỗi 1..{max_len} ký tự")
    return value.strip()


def _choice(value: str | None, name: str, allowed: tuple) -> str | None:
    if value is None or value == "":
        return None
    if value not in allowed:
        raise InvalidArgument(f"{name} phải là một trong {list(allowed)}")
    return value


# ---------------------------------------------------------------- nguồn dữ liệu
def _db_rows(sql: str, params: list) -> list[dict[str, Any]]:
    with psycopg.connect(DB_DSN, password=os.environ["APP_DB_PASSWORD"], row_factory=dict_row, autocommit=True) as conn:
        rows = conn.execute(sql, params).fetchall()
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()} for r in rows]


def _pipeline(path: str, params: dict | None = None) -> Any:
    headers = {"Authorization": f"Bearer {os.environ['PIPELINE_TOKEN']}"}
    try:
        r = httpx.get(f"{PIPELINE_URL}{path}", params=params, headers=headers, timeout=PIPELINE_TIMEOUT_S)
    except httpx.HTTPError as e:
        raise RuntimeError(f"không gọi được pipeline: {type(e).__name__}") from e
    if r.status_code == 404:
        raise LookupError(r.json().get("detail", "không tìm thấy") if r.headers.get("content-type", "").startswith("application/json") else "không tìm thấy")
    if r.status_code == 409:
        raise ChangedDuringRead()
    r.raise_for_status()
    return r.json()


class ChangedDuringRead(Exception):
    """Gold vừa công bố phiên bản mới trong lúc đọc nhiều trang."""


DATASETS = {
    "crm.accounts": {
        "source": "Postgres capstone (CRM, dữ liệu sống)", "tool": "read_crm",
        "description": "Khách hàng doanh nghiệp: tên, vùng, phân khúc, trạng thái, hạn mức tín dụng hiện tại.",
        "columns": {"id": "mã khách hàng C-<số>", "display_name": "tên hiển thị", "region": "vùng",
                    "segment": "sme | mid | enterprise", "status": "active | paused | pending",
                    "credit_vnd": "hạn mức tín dụng (VND)", "updated_at": "thời điểm cập nhật"},
    },
    "erp.orders": {
        "source": "Postgres capstone (ERP, dữ liệu sống)", "tool": "read_erp(kind='orders')",
        "description": "Đơn hàng của khách hàng.",
        "columns": {"id": "mã đơn O-<số>", "account_id": "mã khách hàng", "amount_vnd": "giá trị đơn (VND)",
                    "status": "draft | confirmed | paid", "updated_at": "thời điểm cập nhật"},
    },
    "erp.credit_requests": {
        "source": "Postgres capstone (ERP, dữ liệu sống)", "tool": "read_erp(kind='credit_requests')",
        "description": "Yêu cầu nâng hạn mức tín dụng.",
        "columns": {"id": "mã yêu cầu R-<số>", "account_id": "mã khách hàng", "requested_vnd": "hạn mức đề nghị (VND)",
                    "reason": "lý do", "status": "submitted | approved | rejected", "updated_at": "thời điểm cập nhật"},
    },
    "gold.account_facts": {
        "source": "Delta Lake Gold (bản đã công bố, có gold_version)", "tool": "query_gold(view='account_facts')",
        "description": "Số liệu tổng hợp theo khách hàng. confirmed_total_vnd = tổng amount_vnd các đơn "
                       "status IN ('confirmed','paid'); không có đơn thì 0.",
        "columns": {"account_id": "mã khách hàng", "region": "vùng", "credit_vnd": "hạn mức",
                    "confirmed_count": "số đơn confirmed/paid", "confirmed_total_vnd": "doanh thu xác nhận (VND)",
                    "open_requests": "số yêu cầu hạn mức đang submitted"},
    },
    "gold.region_summary": {
        "source": "Delta Lake Gold (bản đã công bố, có gold_version)", "tool": "query_gold(view='region_summary')",
        "description": "Tổng hợp theo vùng: số khách hàng, tổng hạn mức, doanh thu xác nhận.",
        "columns": {"region": "vùng", "account_count": "số khách hàng", "credit_vnd": "tổng hạn mức",
                    "confirmed_total_vnd": "tổng doanh thu xác nhận"},
    },
}


# ---------------------------------------------------------------- MCP server
mcp = FastMCP(SERVER, host="0.0.0.0", port=PORT, stateless_http=True)


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


@mcp.custom_route("/metrics", methods=["GET"])
async def metrics(_: Request) -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@mcp.tool(structured_output=True)
def describe_dataset(ctx: Context, name: str | None = None) -> dict[str, Any]:
    """Mô tả các bộ dữ liệu có thể hỏi: nguồn, ý nghĩa từng cột, tool nào đọc được.

    Dùng khi cần biết có những dữ liệu gì hoặc một cột nghĩa là gì, TRƯỚC khi gọi read_crm / read_erp / query_gold.
    Tham số: name (tùy chọn) là một trong crm.accounts, erp.orders, erp.credit_requests, gold.account_facts,
    gold.region_summary; bỏ trống để liệt kê tất cả.
    Quyền: viewer, analyst, admin, research.
    """
    def run(name):
        name = _choice(name, "name", tuple(DATASETS))
        picked = {name: DATASETS[name]} if name else DATASETS
        return {"datasets": picked}
    return guarded("describe_dataset", ctx, run, name)


@mcp.tool(structured_output=True)
def read_crm(ctx: Context, account_id: str | None = None, region: str | None = None,
             segment: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """Đọc khách hàng trong CRM (dữ liệu sống): tên, vùng, phân khúc, trạng thái, hạn mức tín dụng credit_vnd.

    Dùng khi hỏi về thông tin hoặc hạn mức hiện tại của một khách hàng, hay danh sách khách theo vùng/phân khúc.
    Tham số (đều tùy chọn): account_id dạng C-<số>; region là tên vùng; segment là sme | mid | enterprise;
    limit 1..100 (mặc định 20). Trả về danh sách, sắp theo id; rỗng nếu không có khách phù hợp.
    Quyền: viewer, analyst, admin.
    """
    def run(account_id, region, segment, limit):
        where, params = [], []
        if (a := _account(account_id)) is not None:
            where.append("id = %s"); params.append(a)
        if (r := _text(region, "region")) is not None:
            where.append("region = %s"); params.append(r)
        if (s := _choice(segment, "segment", SEGMENTS)) is not None:
            where.append("segment = %s"); params.append(s)
        params.append(_limit(limit))
        sql = ("SELECT id, display_name, region, segment, status, credit_vnd, updated_at FROM crm.accounts"
               + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id LIMIT %s")
        return _db_rows(sql, params)
    return guarded("read_crm", ctx, run, account_id, region, segment, limit)


@mcp.tool(structured_output=True)
def read_erp(ctx: Context, account_id: str | None = None, kind: str = "orders",
             status: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """Đọc ERP (dữ liệu sống): đơn hàng (kind='orders') hoặc yêu cầu nâng hạn mức (kind='credit_requests').

    Dùng khi hỏi chi tiết đơn hàng hoặc các yêu cầu hạn mức của khách hàng. Để lấy DOANH THU XÁC NHẬN đã tổng hợp
    thì dùng query_gold thay vì tự cộng.
    Tham số: account_id (tùy chọn) dạng C-<số>; kind là orders | credit_requests (mặc định orders);
    status (tùy chọn): với orders là draft | confirmed | paid, với credit_requests là submitted | approved | rejected;
    limit 1..100 (mặc định 20). Trả về danh sách mới cập nhật trước.
    Quyền: analyst, admin. Viewer KHÔNG được gọi.
    """
    def run(account_id, kind, status, limit):
        kind = _choice(kind, "kind", tuple(ERP_STATUS)) or "orders"
        where, params = [], []
        if (a := _account(account_id)) is not None:
            where.append("account_id = %s"); params.append(a)
        if (s := _choice(status, "status", ERP_STATUS[kind])) is not None:
            where.append("status = %s"); params.append(s)
        params.append(_limit(limit))
        cols = ("id, account_id, amount_vnd, status, updated_at" if kind == "orders"
                else "id, account_id, requested_vnd, reason, status, updated_at")
        sql = (f"SELECT {cols} FROM erp.{kind}" + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY updated_at DESC, id LIMIT %s")
        return _db_rows(sql, params)
    return guarded("read_erp", ctx, run, account_id, kind, status, limit)


@mcp.tool(structured_output=True)
def query_gold(ctx: Context, view: str = "account_facts", account_id: str | None = None,
               limit: int = 50) -> dict[str, Any]:
    """Đọc số liệu Gold đã công bố (doanh thu xác nhận, số đơn, yêu cầu đang mở), luôn kèm gold_version.

    Dùng khi hỏi doanh thu xác nhận (confirmed_total_vnd) hoặc số liệu tổng hợp; khi trả lời hãy nêu gold_version.
    Tham số: view là account_facts | region_summary (mặc định account_facts); account_id (tùy chọn, chỉ với
    account_facts) dạng C-<số> để lấy một khách hàng; limit 1..500 (mặc định 50) khi không truyền account_id.
    Trả về {gold_version, view, rows, total?}. Khách hàng không có trong Gold -> lỗi.
    Quyền: viewer, analyst, admin.
    """
    def run(view, account_id, limit):
        view = _choice(view, "view", GOLD_VIEWS) or "account_facts"
        a = _account(account_id)
        if view == "region_summary":
            if a is not None:
                raise InvalidArgument("account_id chỉ dùng với view=account_facts")
            data = _pipeline("/gold/region_summary")
            return {"gold_version": data["gold_version"], "view": view, "rows": data["rows"]}
        if a is not None:
            try:
                fact = _pipeline(f"/facts/{a}")
            except LookupError:
                raise InvalidArgument(f"không có khách hàng {a} trong Gold đã công bố") from None
            version = fact.pop("gold_version")
            return {"gold_version": version, "view": view, "rows": [fact]}
        limit = _limit(limit, 1, 500)
        for _ in range(2):  # Gold đổi phiên bản giữa các trang -> đọc lại từ đầu một lần
            try:
                return _read_all_facts(limit, view)
            except ChangedDuringRead:
                continue
        raise RuntimeError("Gold liên tục đổi phiên bản trong lúc đọc, thử lại sau")
    return guarded("query_gold", ctx, run, view, account_id, limit)


def _read_all_facts(limit: int, view: str) -> dict[str, Any]:
    first = _pipeline("/gold/account_facts", {"offset": 0, "limit": min(limit, 500)})
    version, rows = first["gold_version"], list(first["rows"])
    while len(rows) < min(limit, first["total"]):
        page = _pipeline("/gold/account_facts", {"offset": len(rows), "limit": min(limit - len(rows), 500),
                                                 "gold_version": version})
        if not page["rows"]:
            break
        rows.extend(page["rows"])
    return {"gold_version": version, "view": view, "total": first["total"], "rows": rows[:limit]}


@mcp.tool(structured_output=True)
def get_lineage(ctx: Context, limit: int = 5) -> dict[str, Any]:
    """Nguồn gốc dữ liệu: các lần chạy pipeline gần nhất (bước, thời điểm, đầu vào, đầu ra và số dòng) và gold_version
    đang công bố.

    Dùng khi được hỏi số liệu lấy từ đâu, được tính lúc nào, hoặc dữ liệu lấy từ phiên bản nào (kèm query_gold).
    Tham số: limit 1..50 (mặc định 5) là số sự kiện gần nhất.
    Quyền: viewer, analyst, admin.
    """
    def run(limit):
        limit = _limit(limit, 1, 50)
        try:
            version = _pipeline("/publication").get("gold_version")
        except LookupError:
            version = None  # chưa công bố Gold lần nào
        events = _pipeline("/lineage/events", {"limit": limit})
        return {"gold_version": version, "events": [_compact_event(e) for e in events]}
    return guarded("get_lineage", ctx, run, limit)


def _compact_event(e: dict) -> dict[str, Any]:
    run = e.get("run", {})
    return {
        "step": e.get("job", {}).get("name"), "state": e.get("eventType"), "time": e.get("eventTime"),
        "run_id": run.get("runId"),
        "airflow_run_id": run.get("facets", {}).get("vin_airflow", {}).get("airflow_run_id"),
        "inputs": [i.get("name") for i in e.get("inputs", [])],
        "outputs": [{"name": o.get("name"),
                     "rows": o.get("outputFacets", {}).get("outputStatistics", {}).get("rowCount")}
                    for o in e.get("outputs", [])],
    }


if __name__ == "__main__":
    for var in ("JWT_SECRET", "APP_DB_PASSWORD", "PIPELINE_TOKEN"):
        if not os.environ.get(var):
            raise SystemExit(f"{var} chưa đặt (chạy scripts/init-env)")
    issue("startup-check", "viewer")  # JWT_SECRET sai (ngắn) thì dừng ngay lúc khởi động
    mcp.run(transport="streamable-http")
