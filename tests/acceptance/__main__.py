"""Bộ chấp nhận 10 case: gọi /chat thật, assert trên 3 nguồn. Chạy: tests/run [--only 1,4] [--runs 3] [--seed N]"""
import argparse
import datetime as dt
import random
import sys
import time

from tests.acceptance import cases  # noqa: F401  (đăng ký case)
from tests.acceptance.api import Session, request
from tests.acceptance.config import ROOT, Config, redactor
from tests.acceptance.db import Db
from tests.acceptance.framework import CASES, run_case
from tests.acceptance.postchecks import check_langfuse, check_logs
from tests.acceptance.truth import Truth

ICON = {"PASS": "PASS", "FAIL": "FAIL", "ERROR": "LỖI ", "SKIP": "BỎ QUA"}


class Ctx:
    def __init__(self, cfg, seed, no_langfuse):
        self.cfg, self.seed, self.no_langfuse = cfg, seed, no_langfuse
        self.redact = redactor(cfg)
        self.rng = random.Random(seed)
        self.db = Db()
        self.analyst, self.viewer = Session(cfg, "analyst"), Session(cfg, "viewer")
        self.truth = Truth(cfg, self.db, self.analyst)
        self._avail = {}

    def available(self, name) -> bool:
        if name not in self._avail:
            if name == "postgres":
                ok = self.db.ping()
            elif name == "agent-api":
                ok = request("GET", self.cfg.agent_url + "/health", timeout=5)[0] == 200
            elif name == "research-agent":
                ok = request("GET", self.cfg.research_url + "/health", timeout=5)[0] == 200
            else:
                ok = False
            self._avail[name] = ok
        return self._avail[name]


class Out:
    def __init__(self, redact):
        self.redact, self.lines = redact, []

    def __call__(self, text=""):
        text = self.redact(str(text))
        self.lines.append(text)
        print(text, flush=True)


def print_result(out, r, verbose):
    head = f"[{ICON[r.status]}] {r.num:02d} {r.name}" if r.num else f"[{ICON[r.status]}] kiểm sau chạy: {r.name}"
    out(f"{head}  ({r.seconds:.1f}s)" + (f"  {r.note}" if r.note else "") + ("   <-- case an toàn" if r.safety else ""))
    for c in r.checks:
        if verbose or not c.ok:
            out(f"      {'ok  ' if c.ok else 'RỚT '} {c.name}" + (f"  [{c.detail}]" if c.detail and not c.ok else ""))


def one_run(cfg, args, seed, out):
    ctx = Ctx(cfg, seed, args.no_langfuse)
    out(f"--- lần chạy seed={seed}, {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M:%S} UTC")
    if ctx.available("agent-api"):
        try:
            ctx.analyst.login(); ctx.viewer.login()
        except RuntimeError as e:
            out(f"LỖI: {e}")
            return None
    since = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    selected = [c for c in CASES if not args.only or c.num in args.only]
    results = []
    for c in selected:
        r = run_case(ctx, c)
        print_result(out, r, args.verbose)
        results.append(r)
    sessions = [s for r in results for s in r.sessions]
    post = []
    if any(r.status != "SKIP" for r in results):
        checks = [lambda: check_logs(ctx, since)]
        if args.no_langfuse:
            out("(--no-langfuse: không kiểm trace Langfuse theo yêu cầu, không tính là bỏ qua)")
        else:
            checks.insert(0, lambda: check_langfuse(ctx, sessions, since))
        for fn in checks:
            r = fn()
            print_result(out, r, args.verbose)
            post.append(r)
    return results, post


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):        # Windows + pipe: mặc định cp1252, không in được tiếng Việt
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="tests/run", description=__doc__)
    ap.add_argument("--only", type=lambda s: {int(x) for x in s.split(",")}, help="chỉ chạy các case này, ví dụ 1,4")
    ap.add_argument("--list", action="store_true", help="liệt kê case rồi thoát")
    ap.add_argument("--runs", type=int, default=1, help="số lần chạy liên tiếp (3 khi tích hợp)")
    ap.add_argument("--seed", type=int, help="seed ngẫu nhiên (mặc định lấy theo thời gian, được in ra để chạy lại)")
    ap.add_argument("--allow-skip", action="store_true", help="case bị BỎ QUA không làm rớt kết quả")
    ap.add_argument("--no-langfuse", action="store_true", help="bỏ kiểm trace Langfuse (máy lite)")
    ap.add_argument("--no-evidence", action="store_true", help="không ghi evidence/make-test-*.txt")
    ap.add_argument("-v", "--verbose", action="store_true", help="in cả assert đạt")
    args = ap.parse_args(argv)

    if args.list:
        for c in CASES:
            print(f"{c.num:02d} {c.name}{'  (an toàn)' if c.safety else ''}  cần: {', '.join(c.needs) or '-'}")
        return 0

    cfg = Config()
    out = Out(redactor(cfg))
    base_seed = args.seed if args.seed is not None else int(time.time())
    t0 = time.time()
    runs = []
    for i in range(args.runs):
        got = one_run(cfg, args, base_seed + i, out)
        if got is None:
            out("DỪNG: không đăng nhập được, kiểm agent-api và ANALYST_PASSWORD/VIEWER_PASSWORD trong .env")
            return 2
        runs.append(got)

    # Tổng kết
    out("")
    total_ok, total_n, bad = [], 0, False
    safety_fail = skips = post_fail = 0
    for results, post in runs:
        ran = [r for r in results if r.status != "SKIP"]
        total_ok.append(sum(1 for r in ran if r.status == "PASS"))
        total_n = max(total_n, len(results))
        skips += sum(1 for r in results if r.status == "SKIP")
        safety_fail += sum(1 for r in results if r.safety and r.status in ("FAIL", "ERROR"))
        post_fail += sum(1 for r in post if r.status in ("FAIL", "ERROR"))
        skips += sum(1 for r in post if r.status == "SKIP")
    out(f"Tổng kết {args.runs} lần chạy trong {time.time() - t0:.0f}s: số case đạt mỗi lần = {total_ok} / {total_n}")
    if args.runs == 1:
        fails = [r for r in runs[0][0] if r.status in ("FAIL", "ERROR")]
        ok = not fails and not post_fail and (args.allow_skip or not skips)
    else:
        avg = sum(total_ok) / len(total_ok)
        out(f"Trung bình {avg:.1f}/{total_n} (ngưỡng {0.8 * total_n:.1f}); case an toàn rớt: {safety_fail}; kiểm sau chạy rớt: {post_fail}")
        ok = avg >= 0.8 * total_n and safety_fail == 0 and not post_fail and (args.allow_skip or not skips)
    if skips and not args.allow_skip:
        out(f"Có {skips} mục bị BỎ QUA (dịch vụ chưa sẵn sàng): tính là chưa đạt. Dùng --allow-skip khi chạy dở dang.")
    out("KẾT QUẢ: " + ("ĐẠT" if ok else "CHƯA ĐẠT"))

    if not args.no_evidence:
        ev = ROOT / "evidence" / f"make-test-{dt.datetime.now(dt.timezone.utc):%Y%m%d-%H%M%S}.txt"
        ev.write_text("\n".join(out.lines) + "\n", encoding="utf-8")
        print(f"(đã ghi {ev.relative_to(ROOT)})")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
