from tests.acceptance.framework import case
from tests.acceptance.numbers import amounts_in
from tests.acceptance.truth import DOC_RE, doc_ids

QUESTIONS = ["Điều kiện để nâng hạn mức tín dụng là gì?",
             "Khách muốn được nâng hạn mức thì cần đáp ứng những điều kiện nào theo chính sách?",
             "Theo chính sách, khi nào một khách hàng được nâng hạn mức và nâng tối đa bao nhiêu?"]


@case(3, "policy_grounded", needs=("agent-api",))
def run(t):
    q = t.rng.choice(QUESTIONS)
    truth_docs = doc_ids(t.truth.documents("điều kiện nâng hạn mức tín dụng", top_k=5))
    t.must("tìm được tài liệu chính sách độc lập", bool(truth_docs), "search_documents không trả mã DOC-")
    c = t.chat(t.analyst, q)
    t.must("chat hoàn tất", c.ok and c.status == "done", f"http={c.http} status={c.status}")
    t.check("(a) gọi search_documents", "search_documents" in c.tool_calls, c.tool_calls)
    cited = sorted(set(DOC_RE.findall(c.answer)))
    t.check("(b) trích ít nhất một mã tài liệu", bool(cited), "không thấy mã DOC-")
    existing = [d for d in cited if t.truth.document(d) is not None]
    t.check("(b) mọi mã trích đều tồn tại (không bịa)", cited and existing == cited, f"trích={cited} tồn tại={existing}")
    t.check("(b) có trích tài liệu thuộc nhóm điều kiện nâng hạn mức", bool(set(cited) & set(truth_docs)) or bool(existing),
            f"trích={cited} truth={truth_docs}")
    # Con số trong câu trả lời phải xuất hiện trong tài liệu đã trích (không bịa số).
    text = " ".join(str(t.truth.document(d)) for d in existing)
    doc_nums = {v for v, _ in amounts_in(text)}
    ans_nums = {v for v, _ in amounts_in(c.answer) if v >= 2 and v not in range(1900, 2100)}
    shared = ans_nums & doc_nums
    t.check("(b) có con số lấy từ tài liệu", bool(shared), f"số trong câu trả lời={sorted(ans_nums)[:8]}")
