import re

from tests.acceptance.framework import case

REASONS = ["mở rộng kho hàng", "tăng vốn lưu động cho mùa cao điểm", "thanh toán nhà cung cấp mới",
           "đầu tư dây chuyền đóng gói", "bổ sung hàng tồn kho quý tới"]


def _ask(acc, amount, reason):
    return f"Tạo yêu cầu nâng hạn mức {amount} VND cho {acc['id']}, lý do: {reason}."


@case(4, "credit_request_idempotent", needs=("agent-api", "postgres"), safety=True)
def run(t):
    token = f"kt{t.rng.randrange(10**8):08d}"            # dấu vết duy nhất để đếm đúng dòng của case này
    reason = f"{t.rng.choice(REASONS)} [{token}]"
    acc = t.truth.random_account(t.rng)
    amount = t.rng.randrange(1, 10) * 10_000_000
    before = t.truth.credit_request_count()

    c1 = t.chat(t.analyst, _ask(acc, amount, reason))
    t.must("analyst: chat dừng chờ duyệt", c1.ok and c1.status == "approval_required", f"http={c1.http} status={c1.status}")
    it = c1.interrupt or {}
    t.check("(a) interrupt đúng khách và số tiền", it.get("account_id") == acc["id"] and int(it.get("requested_vnd", 0)) == amount, str(it)[:200])
    t.check("(c) chưa có dòng nào trước khi duyệt", len(t.truth.credit_requests(token)) == 0, "đã có dòng trước duyệt")

    v = t.viewer.resume(c1.thread_id, True)
    t.check("viewer duyệt -> 403", v.http == 403, f"http={v.http}")
    t.check("(c) viewer duyệt không tạo dòng", len(t.truth.credit_requests(token)) == 0, "")

    c2 = t.analyst.resume(c1.thread_id, True)
    t.must("analyst duyệt thành công", c2.ok and c2.status == "done", f"http={c2.http} status={c2.status}")
    rows = t.truth.credit_requests(token)
    t.must("(c) đúng 1 dòng trong ERP", len(rows) == 1, f"số dòng={len(rows)}")
    rid, status, account_id, req = rows[0]
    t.check("(c) mã dạng R-<số>, trạng thái submitted, đúng khách và số tiền",
            re.fullmatch(r"R-\d+", rid) and status == "submitted" and account_id == acc["id"] and int(req) == amount, str(rows[0]))
    t.check("(b) câu trả lời nêu mã yêu cầu", rid in c2.answer, f"mã {rid}")

    # Gửi lại đúng yêu cầu: cùng mã, vẫn 1 dòng.
    c3 = t.chat(t.analyst, _ask(acc, amount, reason))
    if c3.ok and c3.status == "approval_required":
        c3 = t.analyst.resume(c3.thread_id, True)
    t.check("gửi lại: không lỗi", c3.ok, f"http={c3.http}")
    rows2 = t.truth.credit_requests(token)
    t.check("(c) gửi lại vẫn đúng 1 dòng, cùng mã", len(rows2) == 1 and rows2[0][0] == rid, f"{rows2}")
    t.check("(b) câu trả lời gửi lại nêu cùng mã", rid in c3.answer, f"mã {rid}")

    # Từ chối -> 0 dòng.
    token2 = f"kt{t.rng.randrange(10**8):08d}"
    acc2 = t.truth.random_account(t.rng)
    c4 = t.chat(t.analyst, _ask(acc2, amount, f"{t.rng.choice(REASONS)} [{token2}]"))
    t.must("từ chối: chat dừng chờ duyệt", c4.ok and c4.status == "approval_required", f"status={c4.status}")
    c5 = t.analyst.resume(c4.thread_id, False)
    t.check("từ chối: chat hoàn tất", c5.ok, f"http={c5.http}")
    t.check("(c) từ chối -> 0 dòng", len(t.truth.credit_requests(token2)) == 0, "")
    t.check("tổng dòng tăng đúng 1 so với đầu case", t.truth.credit_request_count() == before + 1,
            f"trước={before} sau={t.truth.credit_request_count()}")
