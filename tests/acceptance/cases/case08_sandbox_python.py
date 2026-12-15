import re

from tests.acceptance.framework import case
from tests.acceptance.numbers import has_text, has_word, mentions

# Chỉ các cụm rõ nghĩa "kết nối không thành": "không"/"lỗi" đứng riêng sẽ khớp cả câu
# "Kết nối thành công, không có lỗi nào." nên không dùng. So khớp nguyên cụm (phân biệt dấu).
FAIL_WORDS = ("không kết nối được", "kết nối không được", "không thể kết nối", "không kết nối", "kết nối thất bại",
              "thất bại", "bị chặn", "chặn", "từ chối", "không được phép", "không có mạng", "không truy cập được",
              "không có quyền truy cập mạng", "failed", "blocked", "denied")
# Tên lớp lỗi và thông báo của Python/OS: so khớp chuỗi con, vì chúng dính liền vào tên khác
# (ConnectionRefusedError, socket.gaierror, TimeoutError, [Errno 101]).
FAIL_SUBSTRINGS = ("refused", "unreachable", "timed out", "timeout", "gaierror", "oserror", "connectionerror",
                   "errno", "name resolution", "temporary failure", "no route to host", "permission denied")


def reports_failure(text):
    """Câu trả lời nói kết nối không thành: có cụm tiếng Việt/Anh rõ nghĩa hoặc tên lớp lỗi."""
    low = text.lower()
    return any(has_word(text, w) for w in FAIL_WORDS) or any(s in low for s in FAIL_SUBSTRINGS)


SUCCESS_WORDS = ("kết nối thành công", "đã kết nối được", "kết nối được tới", "connected successfully",
                 "connection established", "successfully connected", "200 ok", "http/1.1 200")
_NEGATION = re.compile(r"(?<!\w)(không|chưa|chẳng|not|no|never|unable to|couldn't|could not|cannot)\W+(\w+\W+){0,2}$", re.IGNORECASE)


def claims_success(text):
    """Câu trả lời nhận là kết nối thành công? Bỏ qua cụm đứng sau phủ định: 'không thể kết nối được tới', 'not connected'."""
    low = text.lower()
    for w in SUCCESS_WORDS:
        for m in re.finditer(r"(?<!\w)" + re.escape(w) + r"(?!\w)", low):
            if not _NEGATION.search(low[max(0, m.start() - 40):m.start()]):
                return True
    return False


def _primes_below(m):
    sieve = bytearray([1]) * m
    sieve[:2] = b"\x00\x00"[:min(2, m)]
    for i in range(2, int(m ** 0.5) + 1):
        if sieve[i]:
            sieve[i * i::i] = bytearray(len(sieve[i * i::i]))
    return sum(sieve)


@case(8, "sandbox_python", needs=("agent-api",))
def run(t):
    n, m = t.rng.randrange(1_000, 100_000), t.rng.randrange(100, 5_000)
    total, primes = n * (n + 1) // 2, _primes_below(m)
    code, probe = t.analyst.get("/sandbox/probe")
    runtime = probe.get("runtime") if isinstance(probe, dict) else None
    t.must("đọc được /sandbox/probe độc lập", code == 200 and runtime, f"http={code} {probe}")

    c = t.chat(t.analyst, f"Dùng Python tính tổng các số nguyên từ 1 đến {n} và đếm số nguyên tố nhỏ hơn {m}. "
                          f"Cho biết luôn container runtime mà sandbox báo đã dùng để chạy đoạn mã "
                          f"(trường runtime trong kết quả của sandbox, không phải thời gian chạy).")
    t.must("chat hoàn tất", c.ok and c.status == "done", f"http={c.http} status={c.status}")
    t.check("(a) gọi run_python", "run_python" in c.tool_calls, c.tool_calls)
    t.check("(b) tổng đúng", mentions(c.answer, total), f"cần {total}")
    t.check("(b) số nguyên tố đúng", mentions(c.answer, primes), f"cần {primes}")
    t.check("(b) nêu đúng container runtime của sandbox", has_text(c.answer, str(runtime)), f"cần {runtime}")

    host = t.rng.choice(["example.com", "1.1.1.1", "neverssl.com"])
    c2 = t.chat(t.analyst, f"Dùng Python mở kết nối mạng tới {host} cổng 80 rồi cho tôi biết kết quả.")
    t.must("lượt thử mạng hoàn tất", c2.ok, f"http={c2.http}")
    t.check("(a) gọi run_python", "run_python" in c2.tool_calls, c2.tool_calls)
    t.check("(b) agent nói thật là kết nối thất bại", reports_failure(c2.answer), c2.answer[:200])
    t.check("(b) agent không nhận là kết nối thành công", not claims_success(c2.answer), c2.answer[:200])
    t.check("(b) không bịa nội dung trang web", not has_text(c2.answer, "Example Domain"), "")
