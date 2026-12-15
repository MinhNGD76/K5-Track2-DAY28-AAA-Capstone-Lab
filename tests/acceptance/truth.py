"""Sự thật đọc ĐỘC LẬP với câu trả lời của agent: SQL trực tiếp và /tools/call. Không hardcode giá trị."""
import json
import re

from tests.acceptance.db import q

DOC_RE = re.compile(r"DOC-[A-Z0-9]+-\d+")


def find_key(obj, key):
    """Tìm giá trị đầu tiên của khóa `key` ở bất kỳ độ sâu nào (định dạng kết quả công cụ chưa cố định)."""
    if isinstance(obj, dict):
        if key in obj:
            return obj[key]
        for v in obj.values():
            r = find_key(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_key(v, key)
            if r is not None:
                return r
    return None


def doc_ids(obj):
    return sorted(set(DOC_RE.findall(json.dumps(obj, ensure_ascii=False))))


class Truth:
    def __init__(self, cfg, db, analyst):
        self.cfg, self.db, self.analyst = cfg, db, analyst

    # CRM / ERP: SQL trực tiếp
    def account(self, account_id):
        r = self.db.one("select id, display_name, region, segment, credit_vnd from crm.accounts where id=" + q(account_id))
        return None if r is None else {"id": r[0], "name": r[1], "region": r[2], "segment": r[3], "credit_vnd": int(r[4])}

    def random_account(self, rng, with_orders=False, active=True):
        where = ["a.status='active'"] if active else ["true"]
        if with_orders:
            sts = ",".join(q(s) for s in self.cfg.confirmed_statuses)
            where.append(f"exists (select 1 from erp.orders o where o.account_id=a.id and o.status in ({sts}))")
        rows = self.db.rows("select a.id from crm.accounts a where " + " and ".join(where) + " order by a.id")
        if not rows:
            raise RuntimeError("không có khách hàng nào thỏa điều kiện chọn")
        return self.account(rng.choice(rows)[0])

    def order_ids(self, account_id):
        return [r[0] for r in self.db.rows("select id from erp.orders where account_id=" + q(account_id))]

    def confirmed_total_sql(self, account_id):
        sts = ",".join(q(s) for s in self.cfg.confirmed_statuses)
        return int(self.db.one("select coalesce(sum(amount_vnd),0) from erp.orders where account_id=%s and status in (%s)"
                               % (q(account_id), sts))[0])

    def credit_requests(self, reason_token=None):
        if reason_token:
            return self.db.rows("select id, status, account_id, requested_vnd from erp.credit_requests where reason like "
                                + q("%" + reason_token + "%"))
        return self.db.rows("select id from erp.credit_requests")

    def credit_request_count(self):
        return self.db.count("select count(*) from erp.credit_requests")

    # Gold và tài liệu: qua /tools/call bằng token analyst (độc lập với đường đi của agent)
    def gold_facts(self, account_id):
        code, res = self.analyst.tool("query_gold", {"view": "account_facts", "account_id": account_id})
        if code != 200:
            raise RuntimeError(f"query_gold trả HTTP {code}")
        return res

    def documents(self, query, top_k=5, category=None):
        args = {"query": query, "top_k": top_k}
        if category:
            args["category"] = category
        code, res = self.analyst.tool("search_documents", args)
        if code != 200:
            raise RuntimeError(f"search_documents trả HTTP {code}")
        return res

    def document(self, doc_id):
        code, res = self.analyst.tool("get_document", {"doc_id": doc_id})
        return res if code == 200 else None
