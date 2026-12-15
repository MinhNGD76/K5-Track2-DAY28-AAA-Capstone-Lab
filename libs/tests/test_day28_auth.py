"""Test module day28_auth (issue #11). Chạy ở gốc repo: PYTHONPATH=libs python -m unittest discover -s libs/tests -v

Chỉ cần pyjwt; khóa thử sinh ngẫu nhiên, không dùng .env.
"""
import base64
import json
import os
import re
import secrets
import time
import unittest
from pathlib import Path

import jwt as pyjwt

from day28_auth import (
    ISSUER, RESEARCH_TTL_S, ROLES, TOOL_ROLES, USER_TTL_S,
    Forbidden, InvalidToken, UnknownTool,
    can_call, doc_roles_for, is_role, issue, require_tool, tools_for, verify,
)

SECRET = secrets.token_hex(16)
REPO = Path(__file__).resolve().parents[2]


def b64(obj) -> str:
    return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()


def raw_token(claims: dict, secret: str = SECRET, alg: str = "HS256") -> str:
    return pyjwt.encode(claims, secret, algorithm=alg)


def claims(**over) -> dict:
    now = int(time.time())
    base = {"iss": ISSUER, "sub": "u1", "role": "analyst", "iat": now, "exp": now + 60}
    base.update(over)
    return {k: v for k, v in base.items() if v is not None}


class TokenTest(unittest.TestCase):
    def setUp(self):
        os.environ["JWT_SECRET"] = SECRET

    def test_issue_verify_roundtrip(self):
        for role in ROLES:
            c = verify(issue("u1", role))
            self.assertEqual((c["sub"], c["role"], c["iss"]), ("u1", role, ISSUER))

    def test_default_ttl_by_role(self):
        user = verify(issue("u1", "viewer"))
        research = verify(issue("research-agent", "research"))
        self.assertEqual(user["exp"] - user["iat"], USER_TTL_S)
        self.assertEqual(research["exp"] - research["iat"], RESEARCH_TTL_S)

    def test_alg_none_rejected(self):
        tok = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(claims())}."
        with self.assertRaises(InvalidToken):
            verify(tok)

    def test_other_algorithms_rejected(self):
        with self.assertRaises(InvalidToken):
            verify(raw_token(claims(), alg="HS512"))

    def test_expired_rejected(self):
        with self.assertRaises(InvalidToken):
            verify(raw_token(claims(exp=int(time.time()) - 1)))

    def test_wrong_issuer_rejected(self):
        with self.assertRaises(InvalidToken):
            verify(raw_token(claims(iss="attacker")))

    def test_missing_claims_rejected(self):
        for name in ("role", "sub", "exp", "iss"):
            with self.subTest(missing=name), self.assertRaises(InvalidToken):
                verify(raw_token(claims(**{name: None})))

    def test_unknown_role_forbidden(self):
        with self.assertRaises(Forbidden):
            verify(raw_token(claims(role="superuser")))

    def test_role_wrong_type_forbidden(self):
        # Chữ ký hợp lệ nhưng role không phải chuỗi: phải ra Forbidden (403), không TypeError (500).
        for bad in (["admin"], {"r": "admin"}, 1, True):
            tok = raw_token({**claims(), "role": bad})
            with self.subTest(role=bad), self.assertRaises(Forbidden):
                verify(tok)
        # role = null: PyJWT coi là thiếu claim -> InvalidToken (401), giống trường hợp thiếu role.
        with self.assertRaises(InvalidToken):
            verify(raw_token({**claims(), "role": None}))

    def test_wrong_signature_rejected(self):
        with self.assertRaises(InvalidToken):
            verify(raw_token(claims(), secret=secrets.token_hex(16)))

    def test_garbage_and_empty_rejected(self):
        for tok in ("", "abc", "a.b.c"):
            with self.subTest(tok=tok), self.assertRaises(InvalidToken):
                verify(tok)

    def test_invalid_token_is_pyjwt_error(self):
        # agent-api hiện bắt jwt.InvalidTokenError: đổi sang module chung không phải sửa except.
        self.assertTrue(issubclass(InvalidToken, pyjwt.InvalidTokenError))

    def test_short_secret_refused(self):
        os.environ["JWT_SECRET"] = "short"
        with self.assertRaises(RuntimeError):
            issue("u1", "viewer")
        with self.assertRaises(RuntimeError):
            verify(raw_token(claims()))

    def test_issue_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            issue("u1", "superuser")
        with self.assertRaises(ValueError):
            issue("", "viewer")
        with self.assertRaises(ValueError):
            issue("u1", ["admin"])


class RolesTest(unittest.TestCase):
    def test_viewer_denied_erp_actions_a2a(self):
        for tool in ("read_erp", "create_credit_request", "ask_research_agent"):
            with self.subTest(tool=tool):
                self.assertFalse(can_call("viewer", tool))
                with self.assertRaises(Forbidden):
                    require_tool("viewer", tool)

    def test_research_only_reads_metadata_and_docs(self):
        self.assertEqual(tools_for("research"), {"describe_dataset", "search_documents", "get_document"})

    def test_unknown_tool(self):
        self.assertFalse(can_call("admin", "drop_database"))
        with self.assertRaises(UnknownTool):
            require_tool("admin", "drop_database")

    def test_role_helpers_wrong_type(self):
        for bad in (["admin"], {"r": "admin"}, 1, None):
            with self.subTest(role=bad):
                self.assertFalse(is_role(bad))
                self.assertFalse(can_call(bad, "read_crm"))
                self.assertEqual(tools_for(bad), frozenset())
                self.assertEqual(doc_roles_for(bad), ())
                with self.assertRaises(Forbidden):
                    require_tool(bad, "read_crm")
        with self.assertRaises(UnknownTool):
            require_tool("admin", ["read_crm"])

    def test_matrix_immutable(self):
        with self.assertRaises(TypeError):
            TOOL_ROLES["read_erp"] = {"viewer"}  # type: ignore[index]
        with self.assertRaises(AttributeError):
            TOOL_ROLES["read_erp"].add("viewer")  # type: ignore[attr-defined]

    def test_matrix_matches_conventions(self):
        """TOOL_ROLES phải trùng bảng trong docs/CONVENTIONS.md mục 3 (chống lệch tài liệu và code)."""
        text = (REPO / "docs" / "CONVENTIONS.md").read_text(encoding="utf-8")
        section = text.split("`TOOL_ROLES` (từ API-SPEC):", 1)[1].split("\n## ", 1)[0]
        expected = {}
        for line in section.splitlines():
            m = re.match(r"^\|\s*(`[^|]+`)\s*\|\s*([^|]+?)\s*\|$", line)
            if not m:
                continue
            roles = {r.strip() for r in m.group(2).split(",")}
            for tool in re.findall(r"`([a-z_]+)`", m.group(1)):
                expected[tool] = roles
        self.assertEqual(len(expected), 10)
        self.assertEqual({t: set(r) for t, r in TOOL_ROLES.items()}, expected)

    def test_doc_roles(self):
        self.assertEqual(doc_roles_for("viewer"), ("viewer",))
        self.assertEqual(doc_roles_for("analyst"), ("viewer", "analyst"))
        self.assertEqual(doc_roles_for("research"), ("viewer", "analyst"))
        self.assertEqual(doc_roles_for("admin"), ("viewer", "analyst", "admin"))
        self.assertEqual(doc_roles_for("superuser"), ())


if __name__ == "__main__":
    unittest.main()
