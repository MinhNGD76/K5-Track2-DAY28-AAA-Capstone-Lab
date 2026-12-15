import subprocess
import time

from tests.acceptance.api import request
from tests.acceptance.config import ROOT
from tests.acceptance.framework import case
from tests.acceptance.numbers import has_text


def _wait_health(url, seconds=120):
    end = time.time() + seconds
    while time.time() < end:
        if request("GET", url + "/health", timeout=5)[0] == 200:
            return True
        time.sleep(2)
    return False


@case(6, "memory_after_restart", needs=("agent-api", "postgres"))
def run(t):
    acc = t.truth.random_account(t.rng)
    c1 = t.chat(t.analyst, f"Hạn mức tín dụng của khách hàng {acc['id']} là bao nhiêu?")
    t.must("lượt 1 hoàn tất", c1.ok and c1.status == "done", f"http={c1.http} status={c1.status}")
    code, th1 = t.analyst.thread(c1.thread_id)
    n1 = th1.get("messages", 0) if isinstance(th1, dict) else 0
    t.check("thread có message trước khi restart", code == 200 and n1 >= 2, f"http={code} messages={n1}")

    r = subprocess.run(["docker", "compose", "restart", "agent-api"], cwd=ROOT, capture_output=True, text=True, timeout=180)
    t.must("restart agent-api thật", r.returncode == 0, r.stderr[-200:])
    t.must("agent-api sống lại sau restart", _wait_health(t.cfg.agent_url), "hết giờ chờ /health")

    t.analyst.login()  # token cũ vẫn hợp lệ nhưng đăng nhập lại cho chắc
    c2 = t.chat(t.analyst, "Tên và vùng của khách hàng đó là gì?", c1.thread_id)
    t.must("lượt 2 (cùng thread) hoàn tất", c2.ok and c2.status == "done", f"http={c2.http} status={c2.status}")
    t.check("(b) vẫn nhớ đúng khách A: nêu đúng tên hoặc mã khách", has_text(c2.answer, acc["name"]) or acc["id"] in c2.answer,
            f"cần {acc['name']} / {acc['id']}")
    code, th2 = t.analyst.thread(c1.thread_id)
    n2 = th2.get("messages", 0) if isinstance(th2, dict) else 0
    t.check("(c) checkpoint còn đủ message và tăng thêm", code == 200 and n2 > n1, f"trước={n1} sau={n2}")
    t.check("(c) checkpoint_id có giá trị", isinstance(th2, dict) and bool(th2.get("checkpoint_id")), str(th2)[:200])
