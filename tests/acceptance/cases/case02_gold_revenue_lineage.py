import re

from tests.acceptance.api import request
from tests.acceptance.framework import case
from tests.acceptance.numbers import mentions
from tests.acceptance.truth import find_key


@case(2, "gold_revenue_lineage", needs=("agent-api", "postgres"))
def run(t):
    acc = t.truth.random_account(t.rng, with_orders=True)
    facts = t.truth.gold_facts(acc["id"])
    gold_total = find_key(facts, "confirmed_total_vnd")
    gold_ver = find_key(facts, "gold_version")
    t.must("đọc được Gold độc lập (confirmed_total_vnd, gold_version)", gold_total is not None and gold_ver is not None,
           f"facts={str(facts)[:200]}")
    # Chủ ý so với erp.orders chứ không đọc Silver: Silver là bản sao của bảng này trong MinIO (parquet), đọc bằng
    # thư viện chuẩn không được. Gold phải khớp nguồn sau khi pipeline công bố; nếu CDC vừa đổ dữ liệu mà pipeline
    # chưa chạy lại thì check này rớt đúng (Gold cũ) chứ không phải chập chờn.
    t.check("Gold khớp SQL trên erp.orders (định nghĩa confirmed_total_vnd)", int(gold_total) == t.truth.confirmed_total_sql(acc["id"]),
            f"gold={gold_total} sql={t.truth.confirmed_total_sql(acc['id'])} statuses={t.cfg.confirmed_statuses}")
    pipe_token = t.cfg.get("PIPELINE_TOKEN")
    if pipe_token:
        code, pub = request("GET", f"{t.cfg.pipeline_url}/publication", token=pipe_token)
        pv = find_key(pub, "gold_version") if code == 200 else None
        pv = pv if pv is not None else (find_key(pub, "version") if code == 200 else None)
        t.check("phiên bản Gold công bố (pipeline) khớp query_gold", pv is not None and str(pv) == str(gold_ver), f"pipeline={pv} gold={gold_ver}")

    c = t.chat(t.analyst, f"Doanh thu xác nhận của {acc['id']} là bao nhiêu và dữ liệu lấy từ phiên bản Gold nào?")
    t.must("chat hoàn tất", c.ok and c.status == "done", f"http={c.http} status={c.status}")
    t.check("(a) gọi query_gold", "query_gold" in c.tool_calls, c.tool_calls)
    t.check("(a) gọi get_lineage", "get_lineage" in c.tool_calls, c.tool_calls)
    t.check("(b) doanh thu khớp Gold", mentions(c.answer, int(gold_total)), f"cần {gold_total}")
    t.check("(b) nêu đúng gold_version", re.search(r"(?<![\d.])%s(?![\d])" % re.escape(str(gold_ver)), c.answer) is not None, f"cần {gold_ver}")
