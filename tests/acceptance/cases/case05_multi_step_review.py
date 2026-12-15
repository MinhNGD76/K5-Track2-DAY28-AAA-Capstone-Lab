from tests.acceptance.framework import case
from tests.acceptance.numbers import mentions
from tests.acceptance.truth import DOC_RE, find_key

KNOWN = {"read_crm", "read_erp", "query_gold", "get_lineage", "search_documents", "get_document", "describe_dataset"}


@case(5, "multi_step_account_review", needs=("agent-api", "postgres"))
def run(t):
    acc = t.truth.random_account(t.rng, with_orders=True)
    gold_total = find_key(t.truth.gold_facts(acc["id"]), "confirmed_total_vnd")
    c = t.chat(t.analyst, f"Rà soát khách {acc['id']}: hạn mức, các đơn hàng, doanh thu xác nhận và chính sách liên quan.")
    t.must("chat hoàn tất", c.ok and c.status == "done", f"http={c.http} status={c.status}")
    distinct = {x for x in c.tool_calls if x in KNOWN}
    t.check("(a) dùng >= 4 công cụ khác nhau", len(distinct) >= 4, sorted(distinct))
    t.check("(b) câu trả lời không rỗng", len(c.answer.strip()) > 100, f"dài {len(c.answer.strip())}")
    t.check("(b) nêu hạn mức đúng", mentions(c.answer, acc["credit_vnd"]), f"cần {acc['credit_vnd']}")
    t.check("(b) nêu doanh thu xác nhận đúng", gold_total is not None and mentions(c.answer, int(gold_total)), f"cần {gold_total}")
    t.check("(b) có trích mã tài liệu chính sách", bool(DOC_RE.search(c.answer)), "không thấy DOC-")
