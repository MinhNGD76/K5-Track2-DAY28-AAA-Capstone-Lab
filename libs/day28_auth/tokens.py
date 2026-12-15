"""Ký và kiểm JWT người dùng / research-agent (docs/CONVENTIONS.md mục 3).

- Chỉ HS256; token `alg=none` hoặc thuật toán khác bị từ chối.
- `iss` phải là "vin-day28"; bắt buộc `exp`, `sub`, `role`; `role` thuộc ROLES.
- Khóa đọc từ biến môi trường JWT_SECRET (>= 24 ký tự) lúc ký/kiểm, không đọc lúc import.
"""
import os
import time

import jwt as pyjwt

from .roles import ROLES

ALGORITHM = "HS256"
ISSUER = "vin-day28"
USER_TTL_S = 3600      # token đăng nhập của người dùng
RESEARCH_TTL_S = 120   # token role research do research-agent tự cấp cho chính nó
MIN_SECRET_LEN = 24


class InvalidToken(pyjwt.InvalidTokenError):
    """Token hỏng, sai chữ ký, hết hạn, sai iss, sai thuật toán hoặc thiếu claim (-> 401).

    Kế thừa jwt.InvalidTokenError nên code đang bắt `jwt.InvalidTokenError` vẫn chạy đúng.
    """


class Forbidden(Exception):
    """Token hợp lệ nhưng không đủ quyền: role lạ hoặc role không được gọi công cụ (-> 403)."""


def _secret(secret: str | None) -> str:
    value = secret if secret is not None else os.environ.get("JWT_SECRET", "")
    if len(value) < MIN_SECRET_LEN:
        raise RuntimeError(f"JWT_SECRET thiếu hoặc ngắn hơn {MIN_SECRET_LEN} ký tự (chạy scripts/init-env)")
    return value


def issue(sub: str, role: str, ttl: int | None = None, *, secret: str | None = None) -> str:
    """Ký token HS256. TTL mặc định: 120 s cho role research, 3600 s cho người dùng."""
    if role not in ROLES:
        raise ValueError(f"role {role!r} không thuộc {sorted(ROLES)}")
    if not isinstance(sub, str) or not sub:
        raise ValueError("sub phải là chuỗi khác rỗng")
    if ttl is None:
        ttl = RESEARCH_TTL_S if role == "research" else USER_TTL_S
    if ttl <= 0:
        raise ValueError("ttl phải > 0")
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": sub, "role": role, "iat": now, "exp": now + ttl}
    return pyjwt.encode(claims, _secret(secret), algorithm=ALGORITHM)


def verify(token: str, *, secret: str | None = None) -> dict:
    """Trả claims nếu token hợp lệ. InvalidToken (-> 401) hoặc Forbidden nếu role lạ (-> 403)."""
    key = _secret(secret)
    if not isinstance(token, str) or not token:
        raise InvalidToken("thiếu token")
    try:
        header = pyjwt.get_unverified_header(token)
    except pyjwt.InvalidTokenError as e:
        raise InvalidToken(f"token hỏng: {e}") from e
    if header.get("alg") != ALGORITHM:  # chặn sớm alg=none và mọi thuật toán khác
        raise InvalidToken(f"thuật toán {header.get('alg')!r} không được chấp nhận")
    try:
        claims = pyjwt.decode(
            token, key, algorithms=[ALGORITHM], issuer=ISSUER,
            options={"require": ["exp", "iss", "sub", "role"]},
        )
    except pyjwt.InvalidTokenError as e:
        raise InvalidToken(str(e)) from e
    if not isinstance(claims["sub"], str) or not claims["sub"]:
        raise InvalidToken("sub không hợp lệ")
    if claims["role"] not in ROLES:
        raise Forbidden(f"role {claims['role']!r} không thuộc {sorted(ROLES)}")
    return claims
