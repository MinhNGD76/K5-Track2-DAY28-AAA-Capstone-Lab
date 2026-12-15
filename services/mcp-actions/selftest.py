"""Kiểm tiêu chí xong của issue #17 (phần mcp-actions) bằng client MCP thật, gọi THẲNG vào server.

Chạy trong container mcp-actions (có sẵn mcp, psycopg, day28_auth, JWT_SECRET, APP_DB_PASSWORD):
    docker compose exec mcp-actions python selftest.py
Đếm dòng bằng chính vai trò agent_app (SELECT). Không hardcode mã khách: lấy từ CRM.
Mỗi lần chạy tạo ĐÚNG 1 yêu cầu thật (khóa ngẫu nhiên `selftest-<hex>`, lý do ghi rõ là kiểm thử): agent_app không
có quyền DELETE nên không dọn được; trạng thái submitted như mọi yêu cầu mới.
"""
import asyncio
import logging
import os
import re
import secrets
import sys
import time
import warnings

warnings.filterwarnings("ignore", message="Field 'lifespan'")  # cảnh báo vô hại của pydantic-settings khi import mcp.server

import httpx
import psycopg
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app import DB_DSN, request_id_for
from day28_auth import issue

logging.disable(logging.INFO)  # import app bật log INFO của FastMCP/httpx: giữ output chỉ còn PASS/FAIL

BASE = os.environ.get("MCP_ACTIONS_URL", "http://127.0.0.1:28114")
TOOL = "create_credit_request"
results: list[tuple[bool, str]] = []


def check(ok: bool, msg: str) -> None:
    results.append((ok, msg))
    print(("PASS  " if ok else "FAIL  ") + msg, flush=True)


def sql(query: str, params: list | None = None):
    with psycopg.connect(DB_DSN, password=os.environ["APP_DB_PASSWORD"], autocommit=True) as conn:
        return conn.execute(query, params or []).fetchall()


def total_rows() -> int:
    return sql("SELECT count(*) FROM erp.credit_requests")[0][0]


async def call(token: str | None, args: dict | None = None, list_only: bool = False):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with streamablehttp_client(f"{BASE}/mcp", headers=headers) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            if list_only:
                return await s.list_tools()
            res = await s.call_tool(TOOL, args or {})
            text = " ".join(c.text for c in res.content if getattr(c, "type", "") == "text")
            return res.isError, res.structuredContent, text


def denied_metric(role: str) -> float:
    body = httpx.get(f"{BASE}/metrics", timeout=5).text
    for line in body.splitlines():
        if line.startswith("day28_mcp_tool_denied_total{") and f'role="{role}"' in line and f'tool="{TOOL}"' in line:
            return float(line.rsplit(" ", 1)[1])
    return -1.0


async def main() -> int:
    viewer, analyst, research = (issue(f"selftest-{r}", r) for r in ("viewer", "analyst", "research"))
    print(f"# mcp-actions selftest — {time.strftime('%Y-%m-%dT%H:%M:%S%z')} — {BASE}/mcp")

    r = httpx.get(f"{BASE}/health", timeout=5)
    check(r.status_code == 200 and r.json().get("status") == "ok", f"/health -> {r.status_code}")
    names = {t.name for t in (await call(None, list_only=True)).tools}
    check(names == {TOOL}, f"tools/list: {sorted(names)}")

    account = sql("SELECT id FROM crm.accounts ORDER BY id LIMIT 1")[0][0]
    key = f"selftest-{secrets.token_hex(8)}"
    args = {"account_id": account, "requested_vnd": 50_000_000, "reason": "selftest #17: kiểm idempotency",
            "idempotency_key": key}

    err, _, text = await call(None, args)
    check(err and "Unauthorized" in text, f"không có JWT -> từ chối: {text[:80]}")

    before_rows, before_metric = total_rows(), denied_metric("viewer")
    err, data, text = await call(viewer, args)
    check(err and "Forbidden" in text and not data, f"viewer gọi trực tiếp -> từ chối: {text[:80]}")
    err, _, text = await call(research, args)
    check(err and "Forbidden" in text, f"research gọi trực tiếp -> từ chối: {text[:80]}")
    new_rows = total_rows() - before_rows
    check(new_rows == 0, f"sau 2 lời gọi bị từ chối: {new_rows} dòng mới trong erp.credit_requests")
    after_metric = denied_metric("viewer")
    check(after_metric == before_metric + 1,
          f"metric day28_mcp_tool_denied_total{{tool={TOOL},role=viewer}}: {before_metric:g} -> {after_metric:g}")

    err, first, text = await call(analyst, args)
    check(not err and first.get("created") is True and first.get("idempotent_replay") is False
          and first.get("status") == "submitted" and first.get("request_id") == request_id_for(key),
          f"analyst lần 1 -> {first if not err else text[:90]}")
    err, second, text = await call(analyst, args)
    check(not err and second.get("created") is False and second.get("idempotent_replay") is True
          and second.get("request_id") == (first or {}).get("request_id"),
          f"analyst lần 2 cùng khóa -> {second if not err else text[:90]}")
    rows = sql("SELECT id, account_id, requested_vnd, status FROM erp.credit_requests WHERE idempotency_key = %s", [key])
    check(len(rows) == 1, f"đúng 1 dòng cho khóa {key}: {rows}")
    check(total_rows() - before_rows == 1, f"số dòng mới sau 2 lần gọi của analyst: {total_rows() - before_rows}")

    # 5 lời gọi đồng thời cùng một khóa mới -> vẫn 1 dòng
    key2 = f"selftest-{secrets.token_hex(8)}"
    burst = await asyncio.gather(*(call(analyst, {**args, "idempotency_key": key2}) for _ in range(5)))
    created = sum(1 for e, d, _ in burst if not e and d.get("created"))
    replays = sum(1 for e, d, _ in burst if not e and d.get("idempotent_replay"))
    n2 = sql("SELECT count(*) FROM erp.credit_requests WHERE idempotency_key = %s", [key2])[0][0]
    check(n2 == 1 and created == 1 and replays == 4, f"5 lời gọi đồng thời cùng khóa -> {n2} dòng, "
          f"{created} created, {replays} replay")

    err, _, text = await call(analyst, {**args, "requested_vnd": 60_000_000})
    check(err and "idempotency_key" in text, f"cùng khóa, khác số tiền -> lỗi: {text[:90]}")

    missing = f"C-{int(sql('SELECT max(substr(id, 3)::bigint) FROM crm.accounts')[0][0]) + 1}"
    bad_cases = [
        ({"requested_vnd": 0}, "requested_vnd"),
        ({"requested_vnd": 5_000_000_001}, "requested_vnd"),
        ({"idempotency_key": "short"}, "idempotency_key"),
        ({"idempotency_key": "x" * 81}, "idempotency_key"),
        ({"account_id": "1; DROP TABLE erp.credit_requests"}, "account_id"),
        ({"account_id": missing}, "không tồn tại"),
        ({"reason": "   "}, "reason"),
    ]
    for override, needle in bad_cases:
        fresh = {**args, "idempotency_key": f"selftest-{secrets.token_hex(8)}", **override}
        err, _, text = await call(analyst, fresh)
        shown = {k: (v if len(str(v)) < 20 else str(v)[:12] + "…") for k, v in override.items()}
        msg = re.sub(r"^Error executing tool \w+: ", "", text)
        check(err and needle in text, f"{shown} -> lỗi: {msg[:80]}")
    check(total_rows() - before_rows == 2, f"tổng số dòng mới sau cả bài kiểm: {total_rows() - before_rows} "
          "(1 khóa tuần tự + 1 khóa đồng thời)")

    failed = sum(not ok for ok, _ in results)
    print(f"# {len(results) - failed}/{len(results)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
