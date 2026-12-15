"""agent-api (28101): phân quyền lớp 1, /tools/call (#21), /chat + nhớ hội thoại (#22). Hợp đồng: docs/API-SPEC.md."""
import hmac
import logging
import os
import time
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import PlainTextResponse
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, ConfigDict, Field

import auth
from agent import build_agent, build_tools
from mcp_client import McpClient, McpError

TOOL_CACHE_TTL_S = 300
NUDGE = "Hãy viết câu trả lời cuối cùng bằng tiếng Việt cho câu hỏi trước, dựa trên kết quả công cụ ở trên."
log = logging.getLogger("agent-api")

USERS = {"analyst": os.environ.get("ANALYST_PASSWORD", ""), "viewer": os.environ.get("VIEWER_PASSWORD", "")}
if any(len(p) < 12 for p in USERS.values()):
    raise SystemExit("ANALYST_PASSWORD/VIEWER_PASSWORD thiếu hoặc quá ngắn")
SANDBOX_URL = os.environ.get("SANDBOX_URL", "http://sandbox-runner:28117")
SANDBOX_TOKEN = os.environ.get("SANDBOX_TOKEN", "")
RESEARCH_URL = os.environ.get("RESEARCH_URL", "http://research-agent:28111/")
A2A_TOKEN = os.environ.get("A2A_TOKEN", "")
RESEARCH_TIMEOUT_S = 120  # research-agent tự dừng sau TASK_TIMEOUT_S = 90 s
DB_URL = "postgresql://agent_state:{}@{}:5432/agent".format(
    os.environ.get("AGENT_DB_PASSWORD", ""), os.environ.get("AGENT_DB_HOST", "postgres"))
LANGFUSE_ON = bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"))

mcp = McpClient(os.environ.get("MCP_URL", "http://litellm:4000/mcp/"), os.environ.get("LITELLM_API_KEY", ""))
_tool_cache: dict[str, tuple[float, dict]] = {}

DENIED = Counter("day28_agent_tool_denied_total", "Tool bị từ chối theo vai trò", ["tool", "role"])
CHATS = Counter("day28_agent_chats_total", "Lượt chat theo kết quả", ["outcome"])
for _o in ("ok", "approval_required", "error"):
    CHATS.labels(_o)
# Bucket mặc định dừng ở 10 s; một lượt có nhiều lần gọi tool thường 5-30 s.
CHAT_SECONDS = Histogram("day28_agent_chat_seconds", "Thời gian một lượt chat", buckets=(0.5, 1, 2, 5, 10, 20, 30, 60, 120))


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with AsyncPostgresSaver.from_conn_string(DB_URL) as saver:
        await saver.setup()  # tạo bảng checkpoint nếu chưa có; DB `agent` thuộc agent_state
        app.state.saver = saver
        yield


app = FastAPI(title="agent-api", lifespan=lifespan)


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


async def sandbox(method: str, path: str, body: dict | None = None) -> dict:
    """Gọi sandbox-runner nội bộ bằng SANDBOX_TOKEN (người dùng không bao giờ thấy token này)."""
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.request(method, f"{SANDBOX_URL}{path}", json=body, headers={"Authorization": f"Bearer {SANDBOX_TOKEN}"})
    if r.status_code != 200:
        raise HTTPException(502, f"sandbox trả {r.status_code}")
    return r.json()


async def run_python(code: str) -> dict:
    return await sandbox("POST", "/run", {"code": code})


def _texts(parts) -> str:
    return " ".join(p.get("text", "") for p in parts or [] if isinstance(p, dict) and p.get("kind") == "text").strip()


async def ask_research_agent(question: str) -> dict:
    """Gửi một tác vụ A2A (JSON-RPC message/send, bearer A2A_TOKEN) tới research-agent, chờ trạng thái cuối.
    Trả {answer, sources, task_id}; tác vụ failed / lỗi giao thức -> HTTPException có thông điệp ngắn, không lộ token."""
    question = question.strip()
    if not question:
        raise HTTPException(400, "ask_research_agent cần câu hỏi")
    body = {"jsonrpc": "2.0", "id": uuid4().hex, "method": "message/send",
            "params": {"message": {"role": "user", "messageId": uuid4().hex, "parts": [{"kind": "text", "text": question}]}}}
    try:
        async with httpx.AsyncClient(timeout=RESEARCH_TIMEOUT_S) as c:
            r = await c.post(RESEARCH_URL, json=body, headers={"Authorization": f"Bearer {A2A_TOKEN}"})
    except httpx.HTTPError as e:
        raise HTTPException(503, f"không gọi được research-agent: {type(e).__name__}")
    if r.status_code != 200:
        raise HTTPException(502, f"research-agent trả {r.status_code}")
    data = r.json()
    if "error" in data:
        raise HTTPException(502, f"research-agent báo lỗi: {str(data['error'].get('message', ''))[:200]}")
    task = data.get("result") or {}
    state = (task.get("status") or {}).get("state")
    if state != "completed":
        raise HTTPException(502, f"research-agent: tác vụ {state}: {_texts(((task.get('status') or {}).get('message') or {}).get('parts'))[:200]}")
    arts = {a.get("name"): a.get("parts", []) for a in task.get("artifacts", [])}
    sources = next((p["data"].get("sources", []) for p in arts.get("sources", []) if isinstance(p.get("data"), dict)), [])
    return {"answer": _texts(arts.get("answer")), "sources": sources, "task_id": task.get("id")}


TOOL_CALLS = Counter("day28_agent_tool_calls_total", "Lần gọi tool theo tên và kết quả", ["tool", "outcome"])
for _t in auth.TOOL_ROLES:  # khởi tạo sẵn bằng 0 (CONVENTIONS mục 5)
    for _o in ("ok", "error"):
        TOOL_CALLS.labels(_t, _o)


async def call_tool(claims: dict, tool: str, args: dict):
    """Gọi tool đã qua kiểm quyền; đếm vào day28_agent_tool_calls_total (nhãn tool luôn thuộc TOOL_ROLES)."""
    try:
        result = await _call_tool(claims, tool, args)
    except Exception:
        TOOL_CALLS.labels(tool, "error").inc()
        raise
    TOOL_CALLS.labels(tool, "ok").inc()
    return result


async def _call_tool(claims: dict, tool: str, args: dict):
    if tool == "run_python":
        return await run_python(str(args.get("code", "")))
    if tool == "ask_research_agent":
        return await ask_research_agent(str(args.get("question", "")))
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


@app.get("/sandbox/probe")
async def sandbox_probe(_: dict = Depends(current_user)):
    """{kernel, runtime} của container sandbox, để bộ test đối chiếu độc lập với câu trả lời của agent (case 8)."""
    p = await sandbox("GET", "/probe")
    return {"kernel": p.get("kernel"), "runtime": p.get("runtime")}


# ---------- chat ----------
def text_of(msg) -> str:
    c = getattr(msg, "content", "")
    if isinstance(c, list):
        c = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in c)
    return c or ""


def tracing(claims: dict, key: str) -> dict:
    """Langfuse: 1 trace `agent-chat` mỗi lượt, session = <user>:<thread>, span cho LLM và từng tool. Không có Langfuse thì bỏ qua."""
    if not LANGFUSE_ON:
        return {}
    from langfuse.langchain import CallbackHandler
    return {"callbacks": [CallbackHandler()], "metadata": {"langfuse_session_id": key, "langfuse_user_id": claims["sub"]}}


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=4000)
    thread_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,64}$")


async def run_turn(claims: dict, thread_id: str, agent_input, resuming: bool = False) -> dict:
    """Một lượt agent (tin nhắn mới hoặc tiếp tục sau duyệt). Trả đúng hình dạng /chat trong API-SPEC."""
    key = f"{claims['sub']}:{thread_id}"  # người này không đọc được thread của người khác
    started, outcome = time.monotonic(), "error"

    async def call(name: str, args: dict):
        try:
            return await call_tool(claims, name, args)
        except HTTPException as e:
            return f"LỖI CÔNG CỤ {name}: {e.detail}"

    try:
        try:
            available = await mcp_tools(claims)
        except Exception as e:
            raise HTTPException(503, f"không lấy được công cụ dữ liệu: {type(e).__name__}")
        said: list[str] = []  # tin nhắn người dùng của thread theo thứ tự, điền sau khi đọc checkpoint
        tools, denied = build_tools(claims, available, call, deny, lambda: said)
        agent = build_agent(claims, tools, app.state.saver)
        cfg = {"configurable": {"thread_id": key}, "recursion_limit": 25, "run_name": "agent-chat", **tracing(claims, key)}
        snap = await agent.aget_state(cfg)
        if resuming and not snap.interrupts:
            raise HTTPException(409, "thread này không có yêu cầu nào đang chờ duyệt")
        if not resuming and snap.interrupts:
            raise HTTPException(409, "thread đang có yêu cầu chờ duyệt: gọi POST /chat/resume trước")
        before = len(snap.values.get("messages", []))
        human = [text_of(m) for m in snap.values.get("messages", []) if getattr(m, "type", "") == "human"]
        if not resuming:
            human += [m["content"] for m in agent_input["messages"]]
        said[:] = human
        try:
            result = await agent.ainvoke(agent_input, cfg)
            pending = (await agent.aget_state(cfg)).interrupts
            answer = "" if pending else text_of(result["messages"][-1]).strip()
            if not pending and not answer:  # mô hình dùng hết token cho phần suy luận: nhắc tổng hợp đúng 1 lần
                result = await agent.ainvoke({"messages": [{"role": "user", "content": NUDGE}]}, cfg)
                answer = text_of(result["messages"][-1]).strip()
        except Exception as e:
            log.warning("chat lỗi: %s", type(e).__name__)  # không log nội dung: có thể chứa dữ liệu người dùng
            raise HTTPException(502, f"mô hình hoặc công cụ lỗi: {type(e).__name__}")
        calls = [tc["name"] for m in result["messages"][before:] for tc in (getattr(m, "tool_calls", None) or [])]
        body = {"thread_id": thread_id, "status": "done", "answer": answer,
                "tool_calls": calls, "denied_tools": sorted({c for c in calls if c in denied})}
        if pending:
            body.update(status="approval_required", interrupt=pending[0].value, answer=pending[0].value["message"])
        outcome = "approval_required" if pending else "ok"
        return body
    except HTTPException as e:
        if e.status_code < 500:
            outcome = None  # lỗi phía người gọi (409...) không tính vào availability
        raise
    finally:
        if outcome:
            CHATS.labels(outcome).inc()
            CHAT_SECONDS.observe(time.monotonic() - started)


@app.post("/chat")
async def chat(req: ChatRequest, claims: dict = Depends(current_user)):
    return await run_turn(claims, req.thread_id or uuid4().hex, {"messages": [{"role": "user", "content": req.message}]})


class ResumeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    thread_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    approve: bool


@app.post("/chat/resume")
async def chat_resume(req: ResumeRequest, claims: dict = Depends(current_user)):
    if claims["role"] not in auth.TOOL_ROLES["create_credit_request"]:  # chỉ analyst/admin được duyệt; viewer -> 403
        raise HTTPException(403, deny("create_credit_request", claims["role"]))
    return await run_turn(claims, req.thread_id, Command(resume={"approved": req.approve, "by": claims["sub"]}), resuming=True)


@app.get("/threads/{thread_id}")
async def get_thread(thread_id: str, claims: dict = Depends(current_user)):
    tup = await app.state.saver.aget_tuple({"configurable": {"thread_id": f"{claims['sub']}:{thread_id}"}})
    if tup is None:
        raise HTTPException(404, "không có thread này")
    msgs = tup.checkpoint["channel_values"].get("messages", [])
    return {"thread_id": thread_id, "messages": len(msgs), "checkpoint_id": tup.config["configurable"]["checkpoint_id"],
            "last": [{"role": m.type, "content": text_of(m)[:300]} for m in msgs[-3:]]}


# ---------- vận hành ----------
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)
