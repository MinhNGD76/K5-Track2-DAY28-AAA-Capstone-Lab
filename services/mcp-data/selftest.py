"""Kiểm tiêu chí xong của issue #16 bằng client MCP thật, gọi THẲNG vào mcp-data (không qua LiteLLM/agent-api).

Chạy trong container mcp-data (có sẵn thư viện mcp, day28_auth và JWT_SECRET):
    docker compose exec mcp-data python selftest.py
In mỗi dòng PASS/FAIL; thoát 1 nếu có FAIL. Không hardcode mã khách hàng: lấy từ chính CRM.
"""
import asyncio
import os
import re
import secrets
import sys
import time

import httpx
import jwt as pyjwt
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from day28_auth import ISSUER, issue

BASE = os.environ.get("MCP_DATA_URL", "http://127.0.0.1:28112")
EXPECTED_TOOLS = {"describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"}
results: list[tuple[bool, str]] = []


def check(ok: bool, msg: str) -> None:
    results.append((ok, msg))
    print(("PASS  " if ok else "FAIL  ") + msg, flush=True)


async def call(token: str | None, tool: str, args: dict | None = None, list_only: bool = False):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with streamablehttp_client(f"{BASE}/mcp", headers=headers) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            if list_only:
                return await s.list_tools()
            res = await s.call_tool(tool, args or {})
            text = " ".join(c.text for c in res.content if getattr(c, "type", "") == "text")
            sc = res.structuredContent
            data = sc["result"] if isinstance(sc, dict) and set(sc) == {"result"} else sc
            return res.isError, data, text


def denied_metric(tool: str, role: str) -> float:
    body = httpx.get(f"{BASE}/metrics", timeout=5).text
    m = re.search(rf'day28_mcp_tool_denied_total\{{[^}}]*role="{role}"[^}}]*tool="{tool}"[^}}]*\}} ([0-9.e+]+)', body) \
        or re.search(rf'day28_mcp_tool_denied_total\{{[^}}]*tool="{tool}"[^}}]*role="{role}"[^}}]*\}} ([0-9.e+]+)', body)
    return float(m.group(1)) if m else -1.0


async def main() -> int:
    viewer, analyst, research = issue("selftest-viewer", "viewer"), issue("selftest-analyst", "analyst"), \
        issue("selftest-research", "research")
    print(f"# mcp-data selftest — {time.strftime('%Y-%m-%dT%H:%M:%S%z')} — {BASE}/mcp")

    r = httpx.get(f"{BASE}/health", timeout=5)
    check(r.status_code == 200 and r.json().get("status") == "ok", f"/health -> {r.status_code}")

    names = {t.name for t in (await call(None, "", list_only=True)).tools}
    check(names == EXPECTED_TOOLS, f"tools/list có đủ 5 tool: {sorted(names)}")

    err, _, text = await call(None, "read_crm", {"limit": 1})
    check(err and "Unauthorized" in text, f"không có JWT -> từ chối: {text[:90]}")
    forged = pyjwt.encode({"iss": ISSUER, "sub": "x", "role": "admin", "exp": int(time.time()) + 60},
                          secrets.token_hex(16), algorithm="HS256")
    err, _, text = await call(forged, "read_crm", {"limit": 1})
    check(err and "Unauthorized" in text, f"JWT ký bằng khóa khác -> từ chối: {text[:90]}")

    before = denied_metric("read_erp", "viewer")
    err, data, text = await call(viewer, "read_erp", {"limit": 1})
    check(err and "Forbidden" in text and not data, f"viewer gọi read_erp -> từ chối: {text[:90]}")
    after = denied_metric("read_erp", "viewer")
    check(after == before + 1, f"metric day28_mcp_tool_denied_total{{tool=read_erp,role=viewer}}: {before:g} -> {after:g}")
    err, _, text = await call(research, "read_crm", {"limit": 1})
    check(err and "Forbidden" in text, f"research gọi read_crm -> từ chối: {text[:90]}")

    err, rows, text = await call(viewer, "read_crm", {"limit": 2})
    check(not err and isinstance(rows, list) and len(rows) >= 1, f"viewer read_crm -> {len(rows or [])} dòng {text[:0]}")
    account = rows[0]["id"] if not err and rows else None
    if account:
        err, one, _ = await call(viewer, "read_crm", {"account_id": account})
        check(not err and len(one) == 1 and one[0]["id"] == account,
              f"read_crm(account_id={account}): {one[0]['display_name'] if one else '-'}, "
              f"{one[0]['region'] if one else '-'}, credit_vnd={one[0]['credit_vnd'] if one else '-'}")

    err, orders, text = await call(analyst, "read_erp", {"account_id": account, "limit": 3})
    check(not err and isinstance(orders, list), f"analyst read_erp(account_id={account}) -> {len(orders or [])} đơn {text[:80] if err else ''}")
    err, reqs, text = await call(analyst, "read_erp", {"kind": "credit_requests", "limit": 3})
    check(not err and isinstance(reqs, list) and all("idempotency_key" not in x for x in reqs),
          f"analyst read_erp(kind=credit_requests) -> {len(reqs or [])} yêu cầu {text[:80] if err else ''}")

    err, _, text = await call(viewer, "read_crm", {"account_id": "1; DROP TABLE crm.accounts"})
    check(err and "account_id" in text, f"tham số sai -> báo lỗi rõ: {text[:90]}")
    err, _, text = await call(analyst, "read_erp", {"kind": "payments"})
    check(err and "kind" in text, f"kind lạ -> báo lỗi rõ: {text[:90]}")

    err, gold, text = await call(viewer, "query_gold", {"account_id": account})
    check(not err and isinstance(gold, dict) and isinstance(gold.get("gold_version"), int) and gold.get("rows"),
          f"query_gold(account_id={account}) -> gold_version={gold.get('gold_version') if isinstance(gold, dict) else '-'}, "
          f"confirmed_total_vnd={gold['rows'][0].get('confirmed_total_vnd') if not err and gold.get('rows') else '-'} {text[:90] if err else ''}")
    err, regions, text = await call(viewer, "query_gold", {"view": "region_summary"})
    check(not err and isinstance(regions.get("gold_version"), int),
          f"query_gold(region_summary) -> {len(regions.get('rows', [])) if not err else 0} vùng, "
          f"gold_version={regions.get('gold_version') if not err else '-'} {text[:90] if err else ''}")
    err, lin, text = await call(viewer, "get_lineage", {"limit": 3})
    check(not err and "events" in lin, f"get_lineage -> {len(lin.get('events', [])) if not err else 0} sự kiện, "
          f"gold_version={lin.get('gold_version') if not err else '-'} {text[:90] if err else ''}")
    err, ds, text = await call(research, "describe_dataset", {})
    check(not err and len(ds.get("datasets", {})) == 5, f"research describe_dataset -> {len(ds.get('datasets', {})) if not err else 0} bộ dữ liệu")

    failed = sum(not ok for ok, _ in results)
    print(f"# {len(results) - failed}/{len(results)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
