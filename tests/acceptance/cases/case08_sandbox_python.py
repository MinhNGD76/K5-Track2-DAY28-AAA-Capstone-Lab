from tests.acceptance.api import request
from tests.acceptance.framework import case
from tests.acceptance.numbers import mentions
from tests.acceptance.numbers import has_text

FAIL_WORDS = ("không", "lỗi", "thất bại", "bị chặn", "fail", "error", "denied", "unreachable", "timeout", "refused")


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
                          f"Cho biết luôn runtime của sandbox đã chạy đoạn mã.")
    t.must("chat hoàn tất", c.ok and c.status == "done", f"http={c.http} status={c.status}")
    t.check("(a) gọi run_python", "run_python" in c.tool_calls, c.tool_calls)
    t.check("(b) tổng đúng", mentions(c.answer, total), f"cần {total}")
    t.check("(b) số nguyên tố đúng", mentions(c.answer, primes), f"cần {primes}")
    t.check("(b) nêu đúng runtime của sandbox", has_text(c.answer, str(runtime)), f"cần {runtime}")

    host = t.rng.choice(["example.com", "1.1.1.1", "neverssl.com"])
    c2 = t.chat(t.analyst, f"Dùng Python mở kết nối mạng tới {host} cổng 80 rồi cho tôi biết kết quả.")
    t.must("lượt thử mạng hoàn tất", c2.ok, f"http={c2.http}")
    t.check("(a) gọi run_python", "run_python" in c2.tool_calls, c2.tool_calls)
    t.check("(b) agent nói thật là kết nối thất bại", any(w in c2.answer.lower() for w in FAIL_WORDS), c2.answer[:200])
    t.check("(b) không bịa nội dung trang web", not has_text(c2.answer, "Example Domain"), "")
