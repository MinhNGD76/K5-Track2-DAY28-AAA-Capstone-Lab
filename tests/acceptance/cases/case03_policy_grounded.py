from tests.acceptance.framework import case
import re

from tests.acceptance.numbers import amounts_in
from tests.acceptance.truth import DOC_RE, doc_ids

# Mã tài liệu (DOC-POLICY-03), khách (C-1042), đơn (O-10001) chứa chữ số: xóa trước khi đọc số để không tính là "con số".
_IDS = re.compile(r"\b(?:DOC-[A-Z0-9]+-\d+|[A-Z]{1,4}-\d+)\b")


def _meaningful_numbers(text):
    """Số có nghĩa trong văn bản đã bỏ mã: >= 1000 (số tiền, số ngày lớn) hoặc có đơn vị (%, tháng, ngày, lần, tỷ...)."""
    text = _IDS.sub(" ", text)
    nums = {v for v, _ in amounts_in(text) if v >= 1000 and v not in range(1900, 2100)}
    unit = re.compile(r"(?<![\w.,])(\d+(?:[.,]\d+)?)\s*(%|phần trăm|tháng|ngày|năm|lần|đơn)(?!\w)", re.IGNORECASE)
    nums |= {m.group(1).replace(",", ".") + m.group(2).lower() for m in unit.finditer(text)}
    return nums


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
    t.check("(b) có trích tài liệu thuộc nhóm điều kiện nâng hạn mức", bool(set(cited) & set(truth_docs)),
            f"trích={cited} truth={truth_docs}")
    # Con số trong câu trả lời phải xuất hiện trong tài liệu đã trích (không bịa số).
    text = " ".join(str(t.truth.document(d)) for d in existing)
    doc_nums, ans_nums = _meaningful_numbers(text), _meaningful_numbers(c.answer)
    shared = ans_nums & doc_nums
    t.check("(b) có con số lấy từ tài liệu (không tính mã DOC-/C-)", bool(shared),
            f"số trong câu trả lời={sorted(map(str, ans_nums))[:8]}")
