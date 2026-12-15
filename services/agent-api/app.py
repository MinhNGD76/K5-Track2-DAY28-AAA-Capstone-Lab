"""agent-api (28101): lớp phân quyền thứ nhất + API đối chiếu sự thật cho bộ test (issue #21, API-SPEC)."""
import hmac
import os
import time

import httpx
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, ConfigDict, Field

import auth
from mcp_client import McpClient, McpError

TOOL_CACHE_TTL_S = 300
LOCAL_TOOLS = {"run_python", "ask_research_agent"}  # không đi qua MCP

USERS = {"analyst": os.environ.get("ANALYST_PASSWORD", ""), "viewer": os.environ.get("VIEWER_PASSWORD", "")}
if any(len(p) < 12 for p in USERS.values()):
    raise SystemExit("ANALYST_PASSWORD/VIEWER_PASSWORD thiếu hoặc quá ngắn")
SANDBOX_URL = os.environ.get("SANDBOX_URL", "http://sandbox-runner:28117")
SANDBOX_TOKEN = os.environ.get("SANDBOX_TOKEN", "")

mcp = McpClient(os.environ.get("MCP_URL", "http://litellm:4000/mcp/"), os.environ.get("LITELLM_API_KEY", ""))
_tool_cache: dict[str, tuple[float, dict]] = {}

DENIED = Counter("day28_agent_tool_denied_total", "Tool bị từ chối theo vai trò", ["tool", "role"])

app = FastAPI(title="agent-api")


# ---------- xác thực ----------
def current_user(authorization: str = Header(default="")) -> dict:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "thiếu token")
    try:
        claims = auth.verify(token)
    except auth.Forbidden:
        raise HTTPException(403, "vai trò không hợp lệ")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "token không hợp lệ")
    claims["_token"] = token  # chuyển tiếp cho MCP; không bao giờ log
    return claims


class LoginRequest(BaseModel):
    username: str
    password: str


@app.post("/auth/login")
def login(req: LoginRequest):
    expected = USERS.get(req.username)
    # so sánh cả khi user lạ để thời gian phản hồi không lộ user nào tồn tại
    ok = hmac.compare_digest(req.password.encode(), (expected or "\0").encode()) and expected is not None
    if not ok:
        raise HTTPException(401, "sai tên đăng nhập hoặc mật khẩu")
    return {"access_token": auth.issue(req.username, req.username), "token_type": "bearer", "role": req.username}


# ---------- tool ----------
def deny(tool: str, role: str) -> str:
    """Dùng chung cho /tools/call (403) và agent (#22: tool bị cấm trả chuỗi này thay vì crash)."""
    DENIED.labels(tool, role).inc()
    return f"TỪ CHỐI: vai trò {role} không được dùng công cụ {tool}"


async def mcp_tools(claims: dict) -> dict:
    role = claims["role"]
    hit = _tool_cache.get(role)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    tools = await mcp.list_tools(claims["_token"])
    _tool_cache[role] = (time.monotonic() + TOOL_CACHE_TTL_S, tools)
    return tools


async def run_python(code: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{SANDBOX_URL}/run", json={"code": code}, headers={"Authorization": f"Bearer {SANDBOX_TOKEN}"})
    if r.status_code != 200:
        raise HTTPException(502, f"sandbox trả {r.status_code}")
    return r.json()


async def call_tool(claims: dict, tool: str, args: dict):
    if tool == "run_python":
        return await run_python(str(args.get("code", "")))
    if tool == "ask_research_agent":
        raise HTTPException(503, "ask_research_agent chưa sẵn sàng (issue #24)")
    try:
        tools = await mcp_tools(claims)
    except Exception as e:  # LiteLLM/MCP chưa chạy, timeout...
        raise HTTPException(503, f"không lấy được danh sách tool MCP: {type(e).__name__}")
    if tool not in tools:
        raise HTTPException(503, f"MCP chưa cung cấp tool {tool}")
    try:
        return await mcp.call(claims["_token"], tools[tool].name, args)
    except McpError as e:
        raise HTTPException(502, str(e)[:500])
    except Exception as e:
        raise HTTPException(503, f"gọi tool MCP lỗi: {type(e).__name__}")


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tool: str
    args: dict = Field(default_factory=dict)


@app.post("/tools/call")
async def tools_call(req: ToolCall, claims: dict = Depends(current_user)):
    if req.tool not in auth.TOOL_ROLES:
        raise HTTPException(404, f"không có công cụ {req.tool}")
    if claims["role"] not in auth.TOOL_ROLES[req.tool]:
        raise HTTPException(403, deny(req.tool, claims["role"]))
    return {"tool": req.tool, "result": await call_tool(claims, req.tool, req.args)}


# ---------- vận hành ----------
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)
