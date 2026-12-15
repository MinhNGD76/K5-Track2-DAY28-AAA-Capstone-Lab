"""JWT + bảng quyền theo CONVENTIONS mục 3.

shortcut: bản tạm cho tới khi module dùng chung của issue #11 xong; khi đó thay bằng import từ module đó.
"""
import os
import time

import jwt

ISSUER = "vin-day28"
ROLES = {"viewer", "analyst", "admin", "research"}
USER_TTL_S = 3600

TOOL_ROLES = {
    "describe_dataset": {"viewer", "analyst", "admin", "research"},
    "read_crm": {"viewer", "analyst", "admin"},
    "read_erp": {"analyst", "admin"},
    "query_gold": {"viewer", "analyst", "admin"},
    "get_lineage": {"viewer", "analyst", "admin"},
    "search_documents": {"viewer", "analyst", "admin", "research"},
    "get_document": {"viewer", "analyst", "admin", "research"},
    "create_credit_request": {"analyst", "admin"},
    "run_python": {"viewer", "analyst", "admin"},
    "ask_research_agent": {"analyst", "admin"},
}

SECRET = os.environ.get("JWT_SECRET", "")
if len(SECRET) < 24:
    raise SystemExit("JWT_SECRET thiếu hoặc ngắn hơn 24 ký tự")


class Forbidden(Exception):
    pass


def issue(sub: str, role: str, ttl: int = USER_TTL_S) -> str:
    now = int(time.time())
    return jwt.encode({"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + ttl}, SECRET, algorithm="HS256")


def verify(token: str) -> dict:
    """jwt.InvalidTokenError nếu chữ ký/hạn/issuer sai; Forbidden nếu role lạ."""
    claims = jwt.decode(
        token, SECRET, algorithms=["HS256"], issuer=ISSUER,
        options={"require": ["exp", "iat", "sub", "role"]},
    )
    if claims["role"] not in ROLES:
        raise Forbidden(claims["role"])
    return claims
