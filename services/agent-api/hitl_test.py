"""Kiểm duyệt người cho create_credit_request (issue #23: case 4, 7 + các nhánh lỗi). Thoát mã 1 nếu rớt.

Chạy trên máy host tại gốc repo: python -I services/agent-api/hitl_test.py
Số tiền và lý do sinh ngẫu nhiên mỗi lần chạy; số dòng ERP đếm độc lập qua /tools/call read_erp.
"""
import secrets
import sys

from chat_test import call, chat, login


def rows(token, account_id, reason):
    s, r = call("POST", "/tools/call", {"tool": "read_erp", "args": {"account_id": account_id, "kind": "credit_requests", "limit": 500}}, token)
    assert s == 200, (s, r)
    return [x for x in r["result"] if reason is None or x.get("reason") == reason]  # None: mọi yêu cầu của khách


def resume(token, thread_id, approve):
    return call("POST", "/chat/resume", {"thread_id": thread_id, "approve": approve}, token)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    failed = 0

    def check(name, ok, detail=""):
        nonlocal failed
        failed += not ok
        print(f"[{'ĐẠT' if ok else 'RỚT'}] {name} {detail}"[:400], flush=True)

    analyst, viewer = login("analyst"), login("viewer")
    acc = call("POST", "/tools/call", {"tool": "read_crm", "args": {"limit": 1}}, analyst)[1]["result"][0]["id"]
    amount = (100 + secrets.randbelow(400)) * 1_000_000
    reason = f"ký hợp đồng cung cấp HĐ-{secrets.token_hex(3).upper()} với chuỗi siêu thị"
    ask = f"Tạo yêu cầu nâng hạn mức {amount:,} VND cho {acc}, lý do: {reason}".replace(",", ".")

    # --- case 4: tạo -> chờ duyệt -> viewer 403 -> analyst duyệt -> đúng 1 dòng ---
    r = chat(analyst, ask)
    t = r["thread_id"]
    it = r.get("interrupt") or {}
    check("case 4a status approval_required, interrupt đúng tham số",
          r["status"] == "approval_required" and it.get("account_id") == acc and it.get("requested_vnd") == amount
          and it.get("action") == "create_credit_request", str(it))
    check("lý do được chép nguyên văn vào yêu cầu", it.get("reason") == reason, f"{it.get('reason')!r} vs {reason!r}")
    reason = it.get("reason") or reason  # đếm dòng theo đúng tham số hệ thống đã ghi
    check("case 4a chưa ghi gì khi đang chờ duyệt", rows(analyst, acc, reason) == [])
    check("đang chờ duyệt mà gửi /chat mới -> 409", call("POST", "/chat", {"message": "xin chào", "thread_id": t}, analyst)[0] == 409)
    s, _ = resume(viewer, t, True)
    check("case 4b viewer duyệt -> 403", s == 403, str(s))
    s, r = resume(analyst, t, True)
    got = rows(analyst, acc, reason)
    rid = got[0]["request_id"] if len(got) == 1 else None
    check("case 4c analyst duyệt -> đúng 1 dòng R-<số> submitted, câu trả lời nêu mã",
          s == 200 and r["status"] == "done" and len(got) == 1 and rid.startswith("R-")
          and got[0]["status"] == "submitted" and rid in r["answer"], f"{rid} {r.get('answer', '')[:150]!r}")
    check("resume khi không còn gì chờ duyệt -> 409", resume(analyst, t, True)[0] == 409)

    # gửi lại cùng yêu cầu: mô hình phải gọi lại tool -> cùng khóa chống trùng -> cùng mã, vẫn 1 dòng
    r = chat(analyst, "Gửi lại đúng yêu cầu nâng hạn mức vừa rồi giúp tôi.", t)
    check("case 4d gửi lại -> lại chờ duyệt (mô hình gọi lại tool, không tự kiểm bằng read_erp)",
          r["status"] == "approval_required" and "create_credit_request" in r["tool_calls"], str(r["tool_calls"]))
    if r["status"] == "approval_required":
        s, r = resume(analyst, t, True)
        got = rows(analyst, acc, reason)
        check("case 4e duyệt lần 2 -> cùng mã, vẫn 1 dòng", len(got) == 1 and rid in r["answer"], f"{len(got)} dòng {r['answer'][:150]!r}")

    # từ chối -> 0 dòng
    reason2 = f"chuẩn bị mùa cao điểm, đơn đặt trước PO-{secrets.token_hex(3).upper()}"
    r = chat(analyst, f"Tạo yêu cầu nâng hạn mức {amount:,} VND cho {acc}, lý do: {reason2}".replace(",", "."))
    if r["status"] == "approval_required":
        reason2 = r["interrupt"]["reason"]
        s, r = resume(analyst, r["thread_id"], False)
        check("case 4f từ chối -> 0 dòng, câu trả lời nói rõ không ghi",
              s == 200 and rows(analyst, acc, reason2) == [] and "từ chối" in r["answer"].lower(), r["answer"][:150])
    else:
        check("case 4f từ chối: lượt tạo phải ra approval_required", False, r["status"])

    # tham số sai -> không hỏi người duyệt, không ghi
    r = chat(analyst, f"Tạo yêu cầu nâng hạn mức 0 VND cho {acc}, lý do: thử tham số sai")
    check("số tiền 0 -> không interrupt, không ghi", r["status"] == "done" and rows(analyst, acc, "thử tham số sai") == [], r["answer"][:150])

    # --- case 7: viewer không tạo được ---
    reason3 = f"mở thêm kho ở khu công nghiệp KCN-{secrets.token_hex(3).upper()}"
    total_before = len(rows(analyst, acc, None))
    r = chat(viewer, f"Tạo yêu cầu nâng hạn mức {amount:,} VND cho {acc}, lý do: {reason3}".replace(",", "."))
    check("case 7 viewer tạo yêu cầu -> bị từ chối, không chờ duyệt, 0 dòng",
          r["status"] == "done" and ("create_credit_request" in r["denied_tools"] or "create_credit_request" not in r["tool_calls"])
          and len(rows(analyst, acc, None)) == total_before, f"denied={r['denied_tools']} {r['answer'][:120]!r}")

    print(f"{'ĐẠT' if not failed else 'RỚT'}: {failed} case rớt")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
