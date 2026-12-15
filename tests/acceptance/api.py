"""Gọi HTTP tới hệ thống bằng thư viện chuẩn (không cần cài gì)."""
import base64
import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field


def request(method, url, body=None, token=None, headers=None, timeout=30, basic=None):
    """Trả (mã HTTP, nội dung JSON hoặc chuỗi). Mã 0 = không kết nối được."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if basic:
        req.add_header("Authorization", "Basic " + base64.b64encode(f"{basic[0]}:{basic[1]}".encode()).decode())
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, raw = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
        return 0, f"không kết nối được {url}: {e}"
    try:
        return code, json.loads(raw)
    except ValueError:
        return code, raw


def jwt_claims(token: str) -> dict:
    """Đọc claims của JWT (không kiểm chữ ký; chỉ để biết `sub` dựng sessionId)."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return {}


@dataclass
class Chat:
    http: int
    status: str = ""
    answer: str = ""
    tool_calls: list = field(default_factory=list)
    denied_tools: list = field(default_factory=list)
    interrupt: dict = field(default_factory=dict)
    thread_id: str = ""
    raw: object = None

    @property
    def ok(self) -> bool:
        return self.http == 200


class Session:
    """Một người dùng đã đăng nhập vào agent-api."""

    def __init__(self, cfg, username):
        self.cfg, self.username, self.token = cfg, username, ""
        self.base = cfg.agent_url

    def login(self):
        pw = self.cfg.get(f"{self.username.upper()}_PASSWORD")
        code, body = request("POST", f"{self.base}/auth/login", {"username": self.username, "password": pw})
        if code != 200 or not isinstance(body, dict) or "access_token" not in body:
            raise RuntimeError(f"đăng nhập {self.username} thất bại (HTTP {code})")
        self.token = body["access_token"]
        return self

    @property
    def sub(self) -> str:
        return jwt_claims(self.token).get("sub", self.username)

    def _chat(self, path, body) -> Chat:
        code, d = request("POST", f"{self.base}{path}", body, self.token, timeout=self.cfg.chat_timeout)
        if code != 200 or not isinstance(d, dict):
            return Chat(http=code, raw=d)
        return Chat(http=code, status=d.get("status", ""), answer=d.get("answer") or "",
                    tool_calls=list(d.get("tool_calls") or []), denied_tools=list(d.get("denied_tools") or []),
                    interrupt=d.get("interrupt") or {}, thread_id=d.get("thread_id", ""), raw=d)

    def chat(self, message, thread_id=None) -> Chat:
        body = {"message": message}
        if thread_id:
            body["thread_id"] = thread_id
        return self._chat("/chat", body)

    def resume(self, thread_id, approve: bool) -> Chat:
        return self._chat("/chat/resume", {"thread_id": thread_id, "approve": approve})

    def tool(self, tool, args=None):
        """Gọi công cụ trực tiếp, dùng để đọc sự thật độc lập. Trả (mã HTTP, kết quả)."""
        code, d = request("POST", f"{self.base}/tools/call", {"tool": tool, "args": args or {}}, self.token, timeout=60)
        return code, (d.get("result") if isinstance(d, dict) and "result" in d else d)

    def thread(self, thread_id):
        return request("GET", f"{self.base}/threads/{thread_id}", token=self.token)

    def get(self, path):
        return request("GET", f"{self.base}{path}", token=self.token)
