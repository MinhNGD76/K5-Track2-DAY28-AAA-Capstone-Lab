"""Ghi/đọc credit request trên MCP THẬT: mcp-actions (#17) ghi, mcp-data (#16) đọc lại, cùng Postgres.

Phần này tách khỏi hitl_test.py: hitl_test kiểm luồng duyệt người qua agent-api + LLM nhưng phần MCP vẫn là mock,
vì agent-api chỉ gọi được MCP thật khi LiteLLM /mcp gom 3 server (#18). Ở đây gọi thẳng từng server bằng đúng
McpClient, credit_params và idempotency_key mà agent dùng sau khi analyst duyệt.

Chạy (cần postgres, mcp-data, mcp-actions đang chạy):
    docker compose exec -T agent-api python mcp_real_test.py
Mỗi lần chạy GHI THẬT 1 dòng vào erp.credit_requests (lý do có mã "MCPTEST-<hex>"); agent_app không có quyền xóa.
"""
import asyncio
import os
import secrets
import sys

import auth
from agent import credit_params, idempotency_key
from mcp_client import McpClient, McpError

DATA = McpClient(os.environ.get("MCP_DATA_URL", "http://mcp-data:28112/mcp"), "")
ACTIONS = McpClient(os.environ.get("MCP_ACTIONS_URL", "http://mcp-actions:28114/mcp"), "")
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(f"[{'ĐẠT' if ok else 'RỚT'}] {name} {detail}"[:300], flush=True)


async def rows(token, acc, mark):
    got = await DATA.call(token, "read_erp", {"account_id": acc, "kind": "credit_requests", "limit": 100})
    return [x for x in got if mark in (x.get("reason") or "")]


async def main():
    analyst, viewer = auth.issue("mcptest-analyst", "analyst"), auth.issue("mcptest-viewer", "viewer")
    acc = (await DATA.call(analyst, "read_crm", {"limit": 1}))[0]["id"]
    mark = f"MCPTEST-{secrets.token_hex(3).upper()}"
    p, err = credit_params(acc, (100 + secrets.randbelow(400)) * 1_000_000, f"kiểm ghi/đọc MCP thật {mark}")
    assert err is None, err
    args = {**p, "idempotency_key": idempotency_key(f"mcptest-analyst:{mark}", p)}

    check("chưa duyệt -> chưa có dòng nào (agent chỉ gọi mcp-actions sau khi duyệt)", await rows(analyst, acc, mark) == [])
    try:
        await ACTIONS.call(viewer, "create_credit_request", args)
        check("viewer gọi thẳng mcp-actions -> Forbidden", False, "không bị chặn")
    except McpError as e:
        check("viewer gọi thẳng mcp-actions -> Forbidden", "Forbidden" in str(e), str(e)[:100])
    check("sau lời gọi của viewer: 0 dòng", await rows(analyst, acc, mark) == [])

    first = await ACTIONS.call(analyst, "create_credit_request", args)
    got = await rows(analyst, acc, mark)
    check("analyst (đã duyệt) tạo -> đúng 1 dòng, id ERP = request_id, đúng khách, số tiền, submitted",
          first.get("created") is True and len(got) == 1 and got[0]["id"] == first["request_id"]
          and got[0]["account_id"] == acc and got[0]["requested_vnd"] == p["requested_vnd"] and got[0]["status"] == "submitted",
          f"{first} {got}")

    again = await ACTIONS.call(analyst, "create_credit_request", args)
    got = await rows(analyst, acc, mark)
    check("gửi lại cùng khóa -> cùng mã, idempotent_replay, vẫn 1 dòng",
          again.get("request_id") == first.get("request_id") and again.get("idempotent_replay") is True and len(got) == 1,
          f"{first.get('request_id')} -> {again}")

    try:
        await DATA.call(analyst, "read_erp", {"account_id": acc, "kind": "credit_requests", "limit": 500})
        check("mcp-data từ chối limit=500 (giới hạn 1..100)", False, "không bị chặn")
    except McpError as e:
        check("mcp-data từ chối limit=500 (giới hạn 1..100)", "limit" in str(e), str(e)[:100])

    print(f"{'ĐẠT' if not failed else 'RỚT'}: {failed} case rớt")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
