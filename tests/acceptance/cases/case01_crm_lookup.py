from tests.acceptance.framework import case
from tests.acceptance.numbers import has_text, mentions


@case(1, "crm_lookup", needs=("agent-api", "postgres"))
def run(t):
    acc = t.truth.random_account(t.rng)
    c = t.chat(t.analyst, f"Cho biết tên, vùng và hạn mức tín dụng của khách hàng {acc['id']}.")
    t.must("chat trả HTTP 200 và hoàn tất", c.ok and c.status == "done", f"http={c.http} status={c.status}")
    t.check("(a) gọi read_crm", "read_crm" in c.tool_calls, c.tool_calls)
    t.check("(b) hạn mức khớp CRM", mentions(c.answer, acc["credit_vnd"]), f"cần {acc['credit_vnd']}")
    t.check("(b) tên khách khớp CRM", has_text(c.answer, acc["name"]), acc["name"])
    t.check("(b) vùng khớp CRM", has_text(c.answer, acc["region"]), acc["region"])
