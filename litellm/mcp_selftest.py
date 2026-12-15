"""Kiểm tiêu chí xong của issue #18: gọi 3 MCP server QUA LiteLLM /mcp bằng client MCP thật.

Chạy bởi scripts/verify.d/35-mcp-gateway, đưa vào container mcp-data qua stdin (container đó có sẵn thư viện mcp,
day28_auth, JWT_SECRET, psycopg và APP_DB_PASSWORD để đếm dòng):
    docker compose exec -T -e KEY_AGENT=... -e KEY_RESEARCH=... -e KEY_PIPELINE=... mcp-data python - < litellm/mcp_selftest.py
Khóa LiteLLM nhận qua biến môi trường, không in ra.
"""
import asyncio
import logging
import os
import secrets
import sys
import time
import warnings

warnings.filterwarnings("ignore")
logging.disable(logging.INFO)

import jwt as pyjwt  # noqa: E402
import psycopg  # noqa: E402
from mcp import ClientSession  # noqa: E402
from mcp.client.streamable_http import streamablehttp_client  # noqa: E402

from day28_auth import ISSUER, issue  # noqa: E402

URL = os.environ.get("LITELLM_MCP_URL", "http://litellm:4000/mcp/")
SERVERS = ("mcp_data", "mcp_knowledge", "mcp_actions")  # tên server trong litellm/config.yaml
EXPECTED = {f"mcp_data-{t}" for t in ("describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage")} | \
    {"mcp_knowledge-search_documents", "mcp_knowledge-get_document", "mcp_actions-create_credit_request"}
results: list[tuple[bool, str]] = []


def check(ok: bool, msg: str) -> None:
    results.append((ok, msg))
    print(("PASS  " if ok else "FAIL  ") + msg, flush=True)


def user_headers(token: str | None, servers=SERVERS, sep: str = "") -> dict:
    """JWT người dùng cho từng server: x-mcp-<tên server>-authorization."""
    if token is None:
        return {}
    return {f"x-mcp-{s.replace('_', sep) if sep else s}-authorization": f"Bearer {token}" for s in servers}


async def session(key: str | None, headers: dict, fn):
    h = dict(headers)
    if key:
        h["x-litellm-api-key"] = f"Bearer {key}"
    async with streamablehttp_client(URL, headers=h) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            return await fn(s)


async def tools(key: str | None) -> set:
    return {t.name for t in (await session(key, {}, lambda s: s.list_tools())).tools}


async def call(key: str, headers: dict, tool: str, args: dict):
    res = await session(key, headers, lambda s: s.call_tool(tool, args))
    text = " ".join(c.text for c in res.content if getattr(c, "type", "") == "text")
    sc = res.structuredContent
    data = sc["result"] if isinstance(sc, dict) and set(sc) == {"result"} else sc
    return res.isError, data, text.replace("Error executing tool ", "")


def sql_one(query: str):
    with psycopg.connect("host=postgres dbname=capstone user=agent_app", password=os.environ["APP_DB_PASSWORD"]) as c:
        return c.execute(query).fetchone()[0]


def credit_rows() -> int:
    return sql_one("SELECT count(*) FROM erp.credit_requests")


async def main() -> int:
    agent, research, pipeline = os.environ["KEY_AGENT"], os.environ["KEY_RESEARCH"], os.environ["KEY_PIPELINE"]
    viewer, analyst = issue("gw-viewer", "viewer"), issue("gw-analyst", "analyst")
    print(f"# LiteLLM /mcp selftest — {time.strftime('%Y-%m-%dT%H:%M:%S%z')} — {URL}")

    try:
        await tools(None)
        check(False, "không có x-litellm-api-key -> phải bị LiteLLM từ chối")
    except BaseException as e:  # ExceptionGroup(HTTPStatusError 401)
        sub = getattr(e, "exceptions", [e])[0]
        check("401" in str(sub), f"không có x-litellm-api-key -> {str(sub).splitlines()[0][:60]}")

    names = await tools(agent)
    check(names == EXPECTED, f"key agent-api: tools/list có {len(names)}/8 tool: {sorted(names)}")
    names = await tools(research)
    check(names == {"mcp_knowledge-search_documents", "mcp_knowledge-get_document"},
          f"key research-agent chỉ thấy mcp_knowledge: {sorted(names)}")
    try:
        names = await tools(pipeline)
        check(names == set(), f"key pipeline (không có quyền MCP) thấy {len(names)} tool")
    except BaseException as e:  # LiteLLM chặn ngay lúc initialize
        sub = getattr(e, "exceptions", [e])[0]
        check("403" in str(sub), f"key pipeline (không có quyền MCP) -> {str(sub).splitlines()[0][:60]}")

    err, _, text = await call(agent, user_headers(viewer), "mcp_data-read_erp", {"limit": 1})
    check(err and "Forbidden" in text, f"JWT viewer qua LiteLLM -> mcp-data từ chối read_erp: {text[:70]}")
    before = credit_rows()
    err, _, text = await call(agent, user_headers(viewer), "mcp_actions-create_credit_request",
                              {"account_id": sql_one("SELECT min(id) FROM crm.accounts"), "requested_vnd": 1_000_000, "reason": "gateway selftest",
                               "idempotency_key": f"gw-selftest-{secrets.token_hex(6)}"})
    after = credit_rows()
    check(err and "Forbidden" in text and after == before,
          f"JWT viewer qua LiteLLM -> mcp-actions từ chối, {after - before} dòng mới: {text[:60]}")
    err, rows, text = await call(agent, user_headers(viewer), "mcp_data-read_crm", {"limit": 1})
    check(not err and isinstance(rows, list) and len(rows) == 1, f"JWT viewer qua LiteLLM -> read_crm được: {len(rows or [])} dòng")
    err, rows, text = await call(agent, user_headers(analyst), "mcp_data-read_erp", {"limit": 1})
    check(not err and isinstance(rows, list), f"JWT analyst qua LiteLLM -> read_erp được: {len(rows or [])} dòng {text[:60] if err else ''}")
    err, docs, text = await call(agent, user_headers(viewer), "mcp_knowledge-search_documents",
                                 {"query": "Ai được phê duyệt hạn mức tín dụng?", "top_k": 5})
    roles = {d["min_role"] for d in (docs or {}).get("results", [])} if not err else set()
    check(not err and roles <= {"viewer"},
          f"JWT viewer qua LiteLLM -> search_documents chỉ trả min_role {sorted(roles)} {text[:60] if err else ''}")

    forged = pyjwt.encode({"iss": ISSUER, "sub": "x", "role": "admin", "exp": int(time.time()) + 60},
                          secrets.token_hex(16), algorithm="HS256")
    err, _, text = await call(agent, user_headers(forged), "mcp_data-read_erp", {"limit": 1})
    check(err and "Unauthorized" in text, f"JWT giả (khóa khác, role admin) -> MCP tự verify, từ chối: {text[:60]}")
    err, _, text = await call(agent, {}, "mcp_data-read_crm", {"limit": 1})
    check(err and "Unauthorized" in text, f"chỉ có key LiteLLM, không có JWT người dùng -> từ chối: {text[:60]}")
    err, _, text = await call(agent, user_headers(analyst, servers=("mcp_data",)), "mcp_knowledge-search_documents",
                              {"query": "hạn mức"})
    check(err and "Unauthorized" in text,
          f"JWT gắn cho mcp_data không được chuyển sang mcp_knowledge: {text[:60]}")
    err, _, text = await call(agent, user_headers(analyst, sep="-"), "mcp_data-read_crm", {"limit": 1})
    check(err and "Unauthorized" in text,
          f"header dạng x-mcp-mcp-data-authorization (gạch ngang) KHÔNG được chuyển tiếp: {text[:50]}")

    failed = sum(not ok for ok, _ in results)
    print(f"# {len(results) - failed}/{len(results)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
