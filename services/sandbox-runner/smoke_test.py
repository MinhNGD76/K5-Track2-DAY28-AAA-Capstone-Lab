"""Kiểm sandbox-runner đang chạy (tiêu chí xong của issue #20). Thoát mã 1 nếu có case rớt.

Chạy trong container: docker compose exec sandbox-runner python smoke_test.py
"""
import json
import os
import sys
import urllib.error
import urllib.request

import docker

BASE = os.environ.get("SANDBOX_URL", "http://localhost:28117")
TOKEN = os.environ["SANDBOX_TOKEN"]


def call(method, path, body=None, token=TOKEN):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        return e.code, None


def run(code):
    status, r = call("POST", "/run", {"code": code})
    assert status == 200, f"/run trả {status}"
    return r


n, m = 12345, 1000  # so với kết quả tính độc lập ở đây, không hardcode đáp số
CASES = [
    ("tổng 1..n đúng",
     f"print(sum(range(1, {n} + 1)))",
     lambda r: r["exit_code"] == 0 and r["stdout"].strip() == str(n * (n + 1) // 2)),
    ("đếm số nguyên tố < m đúng",
     f"print(sum(all(k % d for d in range(2, int(k**0.5) + 1)) for k in range(2, {m})))",
     lambda r: r["stdout"].strip() == str(sum(all(k % d for d in range(2, int(k**0.5) + 1)) for k in range(2, m)))),
    ("chạy bằng user 65534",
     "import os; print(os.getuid(), os.getgid())",
     lambda r: r["stdout"].split() == ["65534", "65534"]),
    ("gọi mạng thất bại thật",
     "import urllib.request; urllib.request.urlopen('http://example.com', timeout=3)",
     lambda r: r["exit_code"] != 0 and "URLError" in r["stderr"]),
    ("ghi file ngoài /tmp bị lỗi",
     "open('/pwned', 'w').write('x')",
     lambda r: r["exit_code"] != 0 and ("Read-only" in r["stderr"] or "Permission" in r["stderr"])),
    ("ghi /tmp được",
     "open('/tmp/a.txt', 'w').write('ok'); print(open('/tmp/a.txt').read())",
     lambda r: r["stdout"].strip() == "ok"),
    ("không chạy được file thực thi trong /tmp (noexec)",
     "import shutil, os, subprocess; shutil.copy('/bin/ls', '/tmp/ls'); os.chmod('/tmp/ls', 0o755); subprocess.run(['/tmp/ls'])",
     lambda r: r["exit_code"] != 0 and "PermissionError" in r["stderr"]),
    ("vòng lặp vô hạn -> timed_out",
     "while True: pass",
     lambda r: r["timed_out"] and r["exit_code"] == 137),
    ("fork bomb bị chặn bởi pids_limit",
     "import os, time\nn = 0\ntry:\n    for _ in range(500):\n        if os.fork() == 0:\n            time.sleep(5); os._exit(0)\n        n += 1\nexcept OSError as e:\n    print('blocked', n)",
     lambda r: r["stdout"].startswith("blocked") and int(r["stdout"].split()[1]) < 64),
    ("ăn quá RAM -> bị giết hoặc MemoryError",
     "b = b'x' * (512 << 20); print(len(b))",
     lambda r: r["exit_code"] != 0 and (r["oom_killed"] or "MemoryError" in r["stderr"])),
]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    failed = 0

    def check(name, ok, detail=""):
        nonlocal failed
        failed += not ok
        print(f"[{'ĐẠT' if ok else 'RỚT'}] {name} {detail}")

    check("không token -> 401", call("POST", "/run", {"code": "1"}, token=None)[0] == 401)
    check("token sai -> 401", call("POST", "/run", {"code": "1"}, token="x" * 32)[0] == 401)
    check("người gọi đòi chọn image -> 422", call("POST", "/run", {"code": "1", "image": "alpine"})[0] == 422)
    check("code rỗng -> 422", call("POST", "/run", {"code": ""})[0] == 422)
    check("code > 8000 ký tự -> 422", call("POST", "/run", {"code": "#" * 8001})[0] == 422)

    for name, code, ok in CASES:
        r = run(code)
        brief = {k: r[k] for k in ("exit_code", "timed_out", "oom_killed", "runtime", "seconds")}
        tail = (r["stdout"] or r["stderr"]).strip().splitlines()[-1:] or [""]
        check(name, ok(r), f"{brief} {tail[0][:120]!r}")

    status, p = call("GET", "/probe")
    check("/probe trả kernel và runtime", status == 200 and p["kernel"] and p["runtime"] in ("runc", "runsc"), str(p))

    left = docker.from_env().containers.list(all=True, filters={"label": "day28.sandbox"})
    check("không còn container sandbox sót lại", not left, f"còn {len(left)}")

    status, _ = call("GET", "/health", token=None)
    check("runner vẫn sống sau các case trên", status == 200)
    print(f"{'ĐẠT' if not failed else 'RỚT'}: {failed} case rớt")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
