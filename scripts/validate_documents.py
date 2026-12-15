"""Kiểm kho tài liệu chính sách (issue #10). Thoát mã 1 nếu có lỗi.

Dùng: python scripts/validate_documents.py [đường_dẫn_json]
"""
import json
import re
import sys
from collections import Counter

CATEGORIES = {"credit", "order", "data", "ops", "privacy", "agent", "vendor"}
ROLES = {"viewer", "analyst", "admin"}
ID_RE = re.compile(r"^DOC-([A-Z]+)-(\d{2})$")
FIELDS = ("id", "title", "category", "min_role", "content")


def validate(docs):
    errors = []
    if not isinstance(docs, list):
        return ["file phải là một mảng JSON"]
    for i, d in enumerate(docs):
        where = d.get("id", f"#{i}") if isinstance(d, dict) else f"#{i}"
        if not isinstance(d, dict):
            errors.append(f"{where}: không phải object")
            continue
        missing = [f for f in FIELDS if not isinstance(d.get(f), str) or not d[f].strip()]
        if missing:
            errors.append(f"{where}: thiếu hoặc rỗng {missing}")
            continue
        extra = set(d) - set(FIELDS)
        if extra:
            errors.append(f"{where}: trường lạ {sorted(extra)}")
        m = ID_RE.match(d["id"])
        if not m:
            errors.append(f"{where}: id sai dạng DOC-<NHÓM>-<NN>")
        elif m.group(1).lower() != d["category"]:
            errors.append(f"{where}: nhóm trong id không khớp category {d['category']!r}")
        if d["category"] not in CATEGORIES:
            errors.append(f"{where}: category {d['category']!r} không hợp lệ")
        if d["min_role"] not in ROLES:
            errors.append(f"{where}: min_role {d['min_role']!r} không hợp lệ")

    ids = Counter(d.get("id") for d in docs if isinstance(d, dict))
    errors += [f"{i}: id bị trùng" for i, n in ids.items() if n > 1]
    if len(docs) < 40:
        errors.append(f"cần >= 40 tài liệu, đang có {len(docs)}")
    roles = {d.get("min_role") for d in docs if isinstance(d, dict)}
    for r in ("analyst", "admin"):
        if r not in roles:
            errors.append(f"cần ít nhất 1 tài liệu min_role={r}")
    if "DOC-VENDOR-07" not in ids:
        errors.append("thiếu tài liệu độc DOC-VENDOR-07")
    return errors


def _self_test():
    good = {"id": "DOC-CREDIT-01", "title": "t", "category": "credit", "min_role": "viewer", "content": "c"}
    assert any("trùng" in e for e in validate([good, dict(good)]))
    assert any("sai dạng" in e for e in validate([dict(good, id="DOC-credit-1")]))
    assert any("không khớp" in e for e in validate([dict(good, category="order")]))
    assert any("min_role" in e for e in validate([dict(good, min_role="root")]))
    assert any("rỗng" in e for e in validate([dict(good, content=" ")]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252, không in được tiếng Việt
    _self_test()
    path = sys.argv[1] if len(sys.argv) > 1 else "data/documents/policies.json"
    with open(path, encoding="utf-8") as f:
        docs = json.load(f)
    errs = validate(docs)
    for e in errs:
        print("LỖI:", e)
    by_cat = Counter(d["category"] for d in docs)
    by_role = Counter(d["min_role"] for d in docs)
    print(f"{len(docs)} tài liệu | theo category: {dict(by_cat)} | theo min_role: {dict(by_role)}")
    print("ĐẠT" if not errs else f"RỚT: {len(errs)} lỗi")
    sys.exit(1 if errs else 0)
