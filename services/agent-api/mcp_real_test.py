"""Ghi/đọc credit request trên MCP THẬT qua LiteLLM /mcp (#18): mcp-actions (#17) ghi, mcp-data (#16) đọc lại.

Dùng đúng McpClient (khóa agent-api, header x-mcp-<server>-authorization), credit_params và idempotency_key mà agent
dùng sau khi analyst duyệt, nên kiểm được cả đường gateway lẫn ghi/đọc cùng Postgres mà không phụ thuộc LLM.

Chạy (cần postgres, litellm, mcp-data, mcp-actions đang chạy):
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

GW = McpClient(os.environ.get("MCP_URL", "http://litellm:4000/mcp/"), os.environ.get("LITELLM_API_KEY", ""))
READ_CRM, READ_ERP, CREATE = "mcp_data-read_crm", "mcp_data-read_erp", "mcp_actions-create_credit_request"
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(f"[{'ĐẠT' if ok else 'RỚT'}] {name} {detail}"[:300], flush=True)


async def rows(token, acc, mark):
    got = await GW.call(token, READ_ERP, {"account_id": acc, "kind": "credit_requests", "limit": 100})
    return [x for x in got if mark in (x.get("reason") or "")]


async def main():
    analyst, viewer = auth.issue("mcptest-analyst", "analyst"), auth.issue("mcptest-viewer", "viewer")
    acc = (await GW.call(analyst, READ_CRM, {"limit": 1}))[0]["id"]
    mark = f"MCPTEST-{secrets.token_hex(3).upper()}"
    p, err = credit_params(acc, (100 + secrets.randbelow(400)) * 1_000_000, f"kiểm ghi/đọc MCP thật {mark}")
    assert err is None, err
    args = {**p, "idempotency_key": idempotency_key(f"mcptest-analyst:{mark}", p)}

    check("chưa duyệt -> chưa có dòng nào (agent chỉ gọi mcp-actions sau khi duyệt)", await rows(analyst, acc, mark) == [])
    try:
        await GW.call(viewer, CREATE, args)
        check("viewer qua gateway -> mcp-actions Forbidden", False, "không bị chặn")
    except McpError as e:
        check("viewer qua gateway -> mcp-actions Forbidden", "Forbidden" in str(e), str(e)[:100])
    check("sau lời gọi của viewer: 0 dòng", await rows(analyst, acc, mark) == [])

    first = await GW.call(analyst, CREATE, args)
    got = await rows(analyst, acc, mark)
    check("analyst (đã duyệt) tạo -> đúng 1 dòng, id ERP = request_id, đúng khách, số tiền, submitted",
          first.get("created") is True and len(got) == 1 and got[0]["id"] == first["request_id"]
          and got[0]["account_id"] == acc and got[0]["requested_vnd"] == p["requested_vnd"] and got[0]["status"] == "submitted",
          f"{first} {got}")

    again = await GW.call(analyst, CREATE, args)
    got = await rows(analyst, acc, mark)
    check("gửi lại cùng khóa -> cùng mã, idempotent_replay, vẫn 1 dòng",
          again.get("request_id") == first.get("request_id") and again.get("idempotent_replay") is True and len(got) == 1,
          f"{first.get('request_id')} -> {again}")

    try:
        await GW.call(analyst, READ_ERP, {"account_id": acc, "kind": "credit_requests", "limit": 500})
        check("mcp-data từ chối limit=500 (giới hạn 1..100)", False, "không bị chặn")
    except McpError as e:
        check("mcp-data từ chối limit=500 (giới hạn 1..100)", "limit" in str(e), str(e)[:100])

    print(f"{'ĐẠT' if not failed else 'RỚT'}: {failed} case rớt")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
