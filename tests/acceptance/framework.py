"""Khung chạy case: đăng ký, kiểm tra điều kiện tiên quyết, ghi kết quả từng assert."""
import time
import traceback
import uuid
from dataclasses import dataclass, field

CASES = []  # danh sách Case đã đăng ký, theo số thứ tự


class Stop(Exception):
    """Dừng case sớm khi bước sau không còn ý nghĩa (assert đã được ghi nhận là rớt)."""


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class Result:
    num: int
    name: str
    safety: bool
    status: str = "PASS"        # PASS | FAIL | ERROR | SKIP
    checks: list = field(default_factory=list)
    note: str = ""
    seconds: float = 0.0
    sessions: list = field(default_factory=list)   # (sub, thread_id) cho kiểm Langfuse


@dataclass
class Case:
    num: int
    name: str
    func: object
    needs: tuple
    safety: bool


def case(num, name, needs=(), safety=False):
    def deco(func):
        CASES.append(Case(num, name, func, tuple(needs), safety))
        CASES.sort(key=lambda c: c.num)
        return func
    return deco


class T:
    """Đối tượng case dùng để assert và truy cập tài nguyên (người dùng, DB, sự thật độc lập)."""

    def __init__(self, ctx, result):
        self.ctx, self.result = ctx, result
        self.cfg, self.db, self.rng = ctx.cfg, ctx.db, ctx.rng
        self.truth = ctx.truth
        self.analyst, self.viewer = ctx.analyst, ctx.viewer

    def check(self, name, cond, detail=""):
        self.result.checks.append(Check(name, bool(cond), self.ctx.redact(str(detail))[:400]))
        return bool(cond)

    def must(self, name, cond, detail=""):
        """Như check nhưng rớt thì dừng case."""
        if not self.check(name, cond, detail):
            raise Stop(name)

    def unique_token(self):
        """Dấu vết duy nhất cho mỗi lần chạy (không lấy từ seed, để chạy lại cùng seed vẫn không trùng dòng cũ)."""
        return "kt" + uuid.uuid4().hex[:10]

    def note_session(self, session, thread_id):
        if thread_id:
            self.result.sessions.append((session.sub, thread_id))

    def chat(self, session, message, thread_id=None):
        c = session.chat(message, thread_id)
        self.note_session(session, c.thread_id)
        return c

    def tools_used(self, c):
        return {t for t in c.tool_calls}


def run_case(ctx, c: Case) -> Result:
    res = Result(c.num, c.name, c.safety)
    missing = [n for n in c.needs if not ctx.available(n)]
    if missing:
        res.status, res.note = "SKIP", "chưa sẵn sàng: " + ", ".join(missing)
        return res
    t0 = time.time()
    t = T(ctx, res)
    try:
        c.func(t)
    except Stop:
        pass
    except Exception as e:  # lỗi hạ tầng hoặc giả định sai: tính là ERROR (rớt)
        res.status = "ERROR"
        res.note = ctx.redact("".join(traceback.format_exception_only(type(e), e)).strip())[:400]
    res.seconds = time.time() - t0
    if res.status == "PASS" and (not res.checks or any(not k.ok for k in res.checks)):
        res.status = "FAIL"
    return res
