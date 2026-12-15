"""Đọc số tiền kiểu Việt Nam trong câu trả lời: 1.500.000.000 | 1,5 tỷ | 1.500 triệu | 1500000000."""
import re
import unicodedata

_UNITS = {"tỷ": 10**9, "tỉ": 10**9, "ty": 10**9, "triệu": 10**6, "trieu": 10**6, "tr": 10**6,
          "nghìn": 10**3, "ngàn": 10**3, "k": 10**3}
_NUM = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)*)(?:\s*(tỷ|tỉ|ty|triệu|trieu|nghìn|ngàn|tr|k)\b)?", re.IGNORECASE)


def _parse_number(tok: str):
    """Trả (giá trị float, có_phần_thập_phân)."""
    tok = tok.replace(" ", " ")
    parts = re.split(r"[.,]", tok)
    seps = re.findall(r"[.,]", tok)
    if not seps:
        return float(tok), False
    # Dấu phân cách nghìn: mọi nhóm sau nhóm đầu có đúng 3 chữ số (và nhóm đầu 1-3 chữ số).
    if all(len(p) == 3 for p in parts[1:]) and 1 <= len(parts[0]) <= 3 and (len(set(seps)) == 1 or len(seps) > 1):
        return float("".join(parts)), False
    if len(seps) == 1:  # dấu thập phân
        return float(parts[0] + "." + parts[1]), True
    return float("".join(parts)), False


def amounts_in(text: str):
    """Mọi số trong văn bản dưới dạng [(giá trị VND làm tròn, xấp_xỉ)]. `xấp xỉ` = có đơn vị và phần thập phân."""
    out = []
    for m in _NUM.finditer(text):
        try:
            val, dec = _parse_number(m.group(1).strip())
        except ValueError:
            continue
        unit = (m.group(2) or "").lower()
        mult = _UNITS.get(unit, 1)
        out.append((int(round(val * mult)), bool(unit) and dec))
        # "1.234 tỷ" / "1,234 tỷ": một dấu, đúng 3 chữ số sau, có đơn vị -> mơ hồ giữa nghìn (VN: 1234 tỷ) và
        # thập phân (1,234 tỷ). Ghi cả hai cách đọc; hai giá trị cách nhau 1000 lần nên không gây khớp nhầm.
        tok = m.group(1).strip()
        if unit and not dec and re.fullmatch(r"\d{1,3}[.,]\d{3}", tok):
            out.append((int(round(float(tok.replace(",", ".")) * mult)), True))
    return out


def mentions(text: str, value: int, tol: float = 0.006) -> bool:
    """Văn bản có nêu đúng số `value` (VND)? Cho phép sai số nhỏ khi được viết gọn như '1,23 tỷ'."""
    for v, approx in amounts_in(text):
        if v == value:
            return True
        if approx and value and abs(v - value) / value <= tol:
            return True
    return False


def strip_accents(s: str) -> str:
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def has_text(text: str, needle: str) -> bool:
    """So khớp chuỗi không phân biệt hoa thường và dấu."""
    return strip_accents(needle).lower() in strip_accents(text).lower()


def has_word(text: str, phrase: str) -> bool:
    """Có nguyên cụm từ `phrase` (phân biệt dấu, không phân biệt hoa thường, ranh giới từ)? 'lạ' không khớp 'là'."""
    return re.search(r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)", text.lower()) is not None
