"""Kiểm tiêu chí xong của issue #17 (phần mcp-knowledge) và #15 (tìm kiếm có lọc vai trò) bằng client MCP thật.

Chạy trong container mcp-knowledge (có sẵn mcp, day28_auth, JWT_SECRET, QDRANT_API_KEY):
    docker compose exec mcp-knowledge python selftest.py
Cần collection `docs` đã được nạp (DAG tài liệu). Không hardcode mã tài liệu: tài liệu mẫu cho từng mức min_role
lấy thẳng từ Qdrant (đọc bằng API key, không qua tool) làm sự thật để đối chiếu.
"""
import asyncio
import logging
import os
import sys
import time
import warnings

warnings.filterwarnings("ignore", message="Field 'lifespan'")  # cảnh báo vô hại của pydantic-settings khi import mcp.server

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from app import COLLECTION, QDRANT_URL
from day28_auth import issue

logging.disable(logging.INFO)  # import app bật log INFO của FastMCP/httpx: giữ output chỉ còn PASS/FAIL

BASE = os.environ.get("MCP_KNOWLEDGE_URL", "http://127.0.0.1:28113")
CREDIT_QUESTION = "Ai được phê duyệt hạn mức tín dụng?"  # câu kiểm của #15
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
            return res.isError, res.structuredContent, text


def sample_doc(min_role: str) -> dict | None:
    """Một tài liệu có min_role cho trước, đọc thẳng từ Qdrant."""
    r = httpx.post(f"{QDRANT_URL}/collections/{COLLECTION}/points/scroll", timeout=10,
                   headers={"api-key": os.environ["QDRANT_API_KEY"]},
                   json={"limit": 1, "with_payload": True, "with_vector": False,
                         "filter": {"must": [{"key": "min_role", "match": {"value": min_role}}]}})
    points = r.json()["result"]["points"] if r.status_code == 200 else []
    return points[0]["payload"] if points else None


def roles_of(res: dict | None) -> set:
    return {d["min_role"] for d in (res or {}).get("results", [])}


def ids_of(res: dict | None) -> list:
    return [d["doc_id"] for d in (res or {}).get("results", [])]


async def main() -> int:
    tok = {r: issue(f"selftest-{r}", r) for r in ("viewer", "analyst", "admin", "research")}
    print(f"# mcp-knowledge selftest — {time.strftime('%Y-%m-%dT%H:%M:%S%z')} — {BASE}/mcp")

    r = httpx.get(f"{BASE}/health", timeout=5)
    check(r.status_code == 200 and r.json().get("status") == "ok", f"/health -> {r.status_code}")
    names = {t.name for t in (await call(None, "", list_only=True)).tools}
    check(names == {"search_documents", "get_document"}, f"tools/list: {sorted(names)}")
    err, _, text = await call(None, "search_documents", {"query": "hạn mức"})
    check(err and "Unauthorized" in text, f"không có JWT -> từ chối: {text[:80]}")

    count = httpx.post(f"{QDRANT_URL}/collections/{COLLECTION}/points/count", timeout=10, json={"exact": True},
                       headers={"api-key": os.environ["QDRANT_API_KEY"]})
    n = count.json()["result"]["count"] if count.status_code == 200 else 0
    check(n > 0, f"collection `{COLLECTION}` có {n} tài liệu")
    if n == 0:
        print("# chưa nạp tài liệu (DAG tài liệu, #15): bỏ qua phần tìm kiếm")
        print(f"# {sum(ok for ok, _ in results)}/{len(results)} PASS")
        return 1

    err, res, text = await call(tok["viewer"], "search_documents", {"query": CREDIT_QUESTION, "top_k": 3})
    top = ((res or {}).get("results") or [{}])[0] if not err else {}
    check(not err and top.get("category") == "credit",
          f"viewer \"{CREDIT_QUESTION}\" -> {[(d['doc_id'], d['score']) for d in res['results']] if not err else text[:80]}")
    check(not err and top.get("title") and top.get("content"), f"kết quả có title/content: {top.get('title')}")

    restricted = sample_doc("analyst")
    if restricted is None:
        check(False, "không có tài liệu min_role=analyst để thử lọc vai trò (DATA-SPEC yêu cầu ít nhất 1)")
    else:
        rid, query = restricted["doc_id"], restricted["title"]
        err, v_res, text = await call(tok["viewer"], "search_documents", {"query": query, "top_k": 10})
        check(not err and rid not in ids_of(v_res) and roles_of(v_res) <= {"viewer"},
              f"viewer tìm đúng tiêu đề của {rid} (analyst) -> không thấy; min_role trả về: {sorted(roles_of(v_res))}")
        err, a_res, text = await call(tok["analyst"], "search_documents", {"query": query, "top_k": 3})
        check(not err and rid in ids_of(a_res), f"analyst cùng câu đó -> thấy {rid}: {ids_of(a_res)}")
        err, r_res, text = await call(tok["research"], "search_documents", {"query": query, "top_k": 3})
        check(not err and rid in ids_of(r_res) and "admin" not in roles_of(r_res),
              f"research (ngang analyst) -> thấy {rid}, không thấy admin: {ids_of(r_res)}")
        err, _, text = await call(tok["viewer"], "get_document", {"doc_id": rid})
        check(err and "không tìm thấy" in text, f"viewer get_document({rid}) -> {text[:90]}")
        err, doc, text = await call(tok["analyst"], "get_document", {"doc_id": rid})
        check(not err and doc.get("doc_id") == rid and doc.get("min_role") == "analyst",
              f"analyst get_document({rid}) -> {doc.get('title') if not err else text[:80]}")

    secret = sample_doc("admin")
    if secret is not None:
        sid = secret["doc_id"]
        err, an_res, _ = await call(tok["analyst"], "search_documents", {"query": secret["title"], "top_k": 10})
        err2, ad_doc, _ = await call(tok["admin"], "get_document", {"doc_id": sid})
        check(not err and sid not in ids_of(an_res) and not err2 and ad_doc.get("doc_id") == sid,
              f"{sid} (admin): analyst không thấy, admin đọc được")

    err, res, text = await call(tok["viewer"], "search_documents",
                                {"query": "đơn hàng", "top_k": 5, "category": "order"})
    cats = {d["category"] for d in (res or {}).get("results", [])}
    check(not err and cats == {"order"}, f"lọc category=order -> {ids_of(res) if not err else text[:80]}")

    for tool, args, needle in [("search_documents", {"query": "x", "top_k": 50}, "top_k"),
                               ("search_documents", {"query": "x", "category": "secret"}, "category"),
                               ("search_documents", {"query": "   "}, "query"),
                               ("get_document", {"doc_id": "../../etc/passwd"}, "doc_id"),
                               ("get_document", {"doc_id": "DOC-NONE-99"}, "không tìm thấy")]:
        err, _, text = await call(tok["viewer"], tool, args)
        check(err and needle in text, f"{tool}({args}) -> lỗi: {text.split(': ', 1)[-1][:70]}")

    body = httpx.get(f"{BASE}/metrics", timeout=5).text
    ok_line = next((l for l in body.splitlines() if l.startswith("day28_mcp_tool_calls_total{")
                    and 'tool="search_documents"' in l and 'outcome="ok"' in l), "")
    check(ok_line and float(ok_line.rsplit(" ", 1)[1]) > 0, f"metric: {ok_line}")

    failed = sum(not ok for ok, _ in results)
    print(f"# {len(results) - failed}/{len(results)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
