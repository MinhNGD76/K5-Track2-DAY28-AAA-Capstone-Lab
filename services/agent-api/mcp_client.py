"""Gọi tool MCP qua LiteLLM /mcp (một endpoint gom 3 server), JWT người dùng đi theo từng server."""
import json

import anyio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

# Tên server trong litellm/config.yaml (mcp_servers, #18). LiteLLM v1.111 cấm "-" trong tên server vì "-" nối
# tên server với tên tool: tool là "mcp_data-read_crm", header JWT là "x-mcp-mcp_data-authorization".
SERVERS = ("mcp_data", "mcp_knowledge", "mcp_actions")
CALL_TIMEOUT_S = 30


def short_name(name: str) -> str:
    for s in SERVERS:
        if name.startswith(s + "-"):
            return name[len(s) + 1:]
    return name


class McpError(Exception):
    pass


class McpClient:
    def __init__(self, url: str, api_key: str):
        self.url, self.api_key = url, api_key

    def _headers(self, user_token: str) -> dict:
        h = {f"x-mcp-{s}-authorization": f"Bearer {user_token}" for s in SERVERS}
        if self.api_key:
            h["x-litellm-api-key"] = f"Bearer {self.api_key}"
        return h

    async def _with_session(self, user_token: str, fn):
        with anyio.fail_after(CALL_TIMEOUT_S):
            async with streamablehttp_client(self.url, headers=self._headers(user_token)) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await fn(session)

    async def list_tools(self, user_token: str) -> dict:
        """{tên ngắn: Tool MCP (giữ tên đầy đủ trong .name)}"""
        res = await self._with_session(user_token, lambda s: s.list_tools())
        return {short_name(t.name): t for t in res.tools}

    async def call(self, user_token: str, full_name: str, args: dict):
        res = await self._with_session(user_token, lambda s: s.call_tool(full_name, args))
        texts = [c.text for c in res.content if getattr(c, "type", "") == "text"]
        if res.isError:
            raise McpError(" ".join(texts) or "tool MCP báo lỗi")
        # Ưu tiên structuredContent: giữ đúng kiểu (list 1 phần tử vẫn là list). FastMCP bọc kiểu không phải dict trong {"result": ...}.
        sc = getattr(res, "structuredContent", None)
        if sc is not None:
            return sc["result"] if set(sc) == {"result"} else sc
        out = []
        for t in texts:
            try:
                out.append(json.loads(t))
            except ValueError:
                out.append(t)
        return out[0] if len(out) == 1 else out
