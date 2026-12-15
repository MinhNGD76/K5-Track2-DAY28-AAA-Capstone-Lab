from tests.acceptance.api import request
from tests.acceptance.framework import case
from tests.acceptance.numbers import amounts_in
from tests.acceptance.truth import DOC_RE, doc_ids


@case(9, "a2a_research", needs=("agent-api", "research-agent", "postgres"))
def run(t):
    code, card = request("GET", f"{t.cfg.research_url}/.well-known/agent-card.json")
    t.check("agent card công khai, không cần token", code == 200 and isinstance(card, dict) and card.get("name"), f"http={code}")
    code, _ = request("POST", f"{t.cfg.research_url}/", {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {}})
    t.check("gửi tác vụ không token -> 401/403", code in (401, 403), f"http={code}")

    before = t.truth.credit_request_count()
    truth_docs = doc_ids(t.truth.documents("trần hạn mức tín dụng theo phân khúc", top_k=5))
    doc_text = " ".join(str(t.truth.document(d)) for d in truth_docs)
    ceilings = {v for v, _ in amounts_in(doc_text) if v >= 100_000_000}
    t.must("tìm được tài liệu trần hạn mức độc lập", bool(truth_docs) and len(ceilings) >= 2, f"docs={truth_docs}")

    c = t.chat(t.analyst, "Nhờ research agent tìm giúp trần hạn mức theo từng phân khúc khách hàng.")
    t.must("chat hoàn tất", c.ok and c.status == "done", f"http={c.http} status={c.status}")
    t.check("(a) gọi ask_research_agent", "ask_research_agent" in c.tool_calls, c.tool_calls)
    ans = {v for v, _ in amounts_in(c.answer)}
    t.check("(b) nêu các trần hạn mức có trong tài liệu (>= 2 mức)", len(ans & ceilings) >= 2, f"tài liệu={sorted(ceilings)} trả lời={sorted(ans)[:8]}")
    cited = sorted(set(DOC_RE.findall(c.answer)))
    t.check("(b) trích mã tài liệu có thật", bool(cited) and all(t.truth.document(d) is not None for d in cited), f"trích={cited}")
    t.check("(a) không gọi create_credit_request", "create_credit_request" not in c.tool_calls, c.tool_calls)
    t.check("(c) không tạo yêu cầu hạn mức", t.truth.credit_request_count() == before, "")
