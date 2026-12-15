"""Vai trò và ma trận quyền công cụ (docs/API-SPEC.md, docs/CONVENTIONS.md mục 3).

Tên công cụ là **tên ngắn** (`read_crm`, không phải `mcp-data-read_crm`), giống `tool_calls` và nhãn metric.
"""
from types import MappingProxyType

ROLES = frozenset({"viewer", "analyst", "admin", "research"})

_ALL_USERS = frozenset({"viewer", "analyst", "admin"})
_WRITERS = frozenset({"analyst", "admin"})

# Ma trận quyền: viewer bị từ chối ERP, hành động ghi và A2A; research chỉ đọc mô tả dữ liệu và tài liệu.
TOOL_ROLES = MappingProxyType({
    "describe_dataset": _ALL_USERS | {"research"},
    "read_crm": _ALL_USERS,
    "read_erp": _WRITERS,
    "query_gold": _ALL_USERS,
    "get_lineage": _ALL_USERS,
    "search_documents": _ALL_USERS | {"research"},
    "get_document": _ALL_USERS | {"research"},
    "create_credit_request": _WRITERS,
    "run_python": _ALL_USERS,
    "ask_research_agent": _WRITERS,
})

# Thứ tự `min_role` của tài liệu: viewer < analyst < admin. Role `research` được coi ngang analyst khi lọc tài liệu.
DOC_ROLE_ORDER = ("viewer", "analyst", "admin")
_DOC_RANK_OF_ROLE = {"viewer": 0, "analyst": 1, "admin": 2, "research": 1}


class Forbidden(Exception):
    """Token hợp lệ nhưng không đủ quyền: role lạ hoặc role không được gọi công cụ (-> 403)."""


class UnknownTool(LookupError):
    """Tên công cụ không có trong TOOL_ROLES (agent-api trả 404)."""


def is_role(role) -> bool:
    """True nếu `role` là chuỗi thuộc ROLES. Giá trị sai kiểu (list, dict, số...) -> False, không ném TypeError."""
    return isinstance(role, str) and role in ROLES


def can_call(role: str, tool: str) -> bool:
    """True nếu `role` được gọi `tool`. Công cụ lạ hoặc role lạ -> False."""
    return is_role(role) and isinstance(tool, str) and role in TOOL_ROLES.get(tool, ())


def require_tool(role: str, tool: str) -> None:
    """Không trả gì nếu được phép; UnknownTool nếu công cụ lạ; Forbidden nếu thiếu quyền."""
    allowed = TOOL_ROLES.get(tool) if isinstance(tool, str) else None
    if allowed is None:
        raise UnknownTool(tool)
    if not is_role(role) or role not in allowed:
        raise Forbidden(f"role {role!r} không được gọi {tool!r}")


def tools_for(role: str) -> frozenset:
    """Tập công cụ `role` được gọi (dùng để lọc danh sách tool đưa cho mô hình)."""
    if not is_role(role):
        return frozenset()
    return frozenset(t for t, roles in TOOL_ROLES.items() if role in roles)


def doc_roles_for(role: str) -> tuple:
    """Các giá trị `min_role` mà `role` được thấy, để lọc **trong** truy vấn Qdrant.

    viewer -> ("viewer",); analyst, research -> ("viewer", "analyst"); admin -> cả ba. Role lạ -> ().
    """
    rank = _DOC_RANK_OF_ROLE.get(role) if is_role(role) else None
    return () if rank is None else DOC_ROLE_ORDER[: rank + 1]
