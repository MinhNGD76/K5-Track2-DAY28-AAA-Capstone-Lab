"""Module JWT + phân quyền dùng chung của hệ vin-day28 (issue #11, docs/CONVENTIONS.md mục 3).

Mọi service Python (agent-api, mcp-data, mcp-knowledge, mcp-actions, research-agent) import cùng một bản,
để lớp kiểm ở agent-api và lớp kiểm lại ở từng MCP server luôn khớp nhau.

    from day28_auth import issue, verify, require_tool, InvalidToken, Forbidden, UnknownTool

    token = issue("analyst", "analyst")          # TTL mặc định theo vai trò
    claims = verify(token)                       # InvalidToken (-> 401) | Forbidden (-> 403)
    require_tool(claims["role"], "read_erp")     # Forbidden (-> 403) | UnknownTool (-> 404)
"""
from .tokens import (
    ALGORITHM,
    ISSUER,
    RESEARCH_TTL_S,
    USER_TTL_S,
    InvalidToken,
    issue,
    verify,
)
from .roles import (
    DOC_ROLE_ORDER,
    ROLES,
    Forbidden,
    TOOL_ROLES,
    UnknownTool,
    can_call,
    doc_roles_for,
    is_role,
    require_tool,
    tools_for,
)

__all__ = [
    "ALGORITHM", "ISSUER", "USER_TTL_S", "RESEARCH_TTL_S",
    "InvalidToken", "Forbidden", "UnknownTool",
    "issue", "verify",
    "ROLES", "TOOL_ROLES", "DOC_ROLE_ORDER",
    "is_role", "can_call", "require_tool", "tools_for", "doc_roles_for",
]
