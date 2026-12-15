"""Kiểm DAG tài liệu (#15) trên stack đang chạy. Chạy trong container pipeline (có sẵn env và module):
    docker compose exec -T pipeline python - < pipeline/tests/docs_check.py
1. Bốn bước qua API như Airflow gọi; Qdrant `docs` đúng cấu hình; chạy lại không embed lại.
2. Tìm kiếm có lọc vai trò ngay trong truy vấn Qdrant (embed câu hỏi qua LiteLLM `embed`).
3. Kịch bản trên một file nguồn tạm: sửa 1 tài liệu, xóa 1 tài liệu, thêm tài liệu sai contract -> 422 và không embed.
   Cuối cùng chạy lại với file thật để lake và Qdrant trở về đúng nguồn.
In PASS/FAIL từng dòng, thoát 1 nếu có FAIL.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, "/app")
import documents  # noqa: E402
from lake import Lake  # noqa: E402
from quality import ContractViolation  # noqa: E402

API = "http://127.0.0.1:28116"
QUESTION = "Ai được phê duyệt hạn mức tín dụng?"
VISIBLE = {"viewer": ["viewer"], "analyst": ["viewer", "analyst"], "admin": ["viewer", "analyst", "admin"]}
results = []


def check(ok, msg):
    results.append(bool(ok))
    print(("PASS  " if ok else "FAIL  ") + msg, flush=True)


def step(name, run_id):
    try:
        return 200, documents.http("POST", f"{API}/steps/{name}", {"airflow_run_id": run_id},
                                   {"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]}, timeout=300)
    except documents.HttpError as e:
        return e.status, None


def search(question, role, limit=5):
    vec = documents._embed_batch([question])[0]
    hits = documents.qdrant("POST", "/points/query", {
        "query": vec, "limit": limit, "with_payload": ["doc_id", "category", "min_role"],
        "filter": {"must": [{"key": "min_role", "match": {"any": VISIBLE[role]}}]}})["result"]["points"]
    return [(h["payload"]["doc_id"], h["payload"]["category"], h["payload"]["min_role"], round(h["score"], 3))
            for h in hits]


def scroll_one(min_role):
    page = documents.qdrant("POST", "/points/scroll", {"limit": 1, "with_payload": True, "with_vector": False,
                            "filter": {"must": [{"key": "min_role", "match": {"value": min_role}}]}})
    points = page["result"]["points"]
    return points[0]["payload"] if points else None


def run_all(lake):
    """Bốn bước gọi trực tiếp (cùng hàm API dùng), dùng cho file nguồn tạm."""
    out = {}
    for fn in (documents.docs_bronze, documents.docs_silver, documents.docs_contract, documents.docs_embed):
        try:
            out[fn.__name__] = fn(lake)[0]
        except ContractViolation as e:
            out[fn.__name__] = {"contract_violation": e.args[0]}
            break
    return out


def main():
    print(f"# docs -> Qdrant check — {time.strftime('%Y-%m-%dT%H:%M:%S%z')}")
    run = f"docs-check-{int(time.time())}"
    statuses = {s: step(s, run) for s in ("docs_bronze", "docs_silver", "docs_contract", "docs_embed")}
    check(all(c == 200 for c, _ in statuses.values()),
          "4 bước qua API: " + ", ".join(f"{s}={c}" for s, (c, _) in statuses.items()))
    source = json.loads(documents.SOURCE.read_text(encoding="utf-8"))
    info = documents.qdrant("GET", "")["result"]
    vectors = info["config"]["params"]["vectors"]
    count = documents.qdrant("POST", "/points/count", {"exact": True})["result"]["count"]
    check(vectors == {**vectors, "size": 384, "distance": "Cosine"}, f"collection `docs`: {vectors['size']} chiều, {vectors['distance']}")
    check(set(info["payload_schema"]) >= {"doc_id", "category", "min_role"},
          f"payload index: {sorted(info['payload_schema'])}")
    check(count == len(source), f"Qdrant có {count} point = {len(source)} tài liệu nguồn")
    ids = {documents.point_id(d["id"]) for d in source}
    page = documents.qdrant("POST", "/points/scroll", {"limit": 256, "with_payload": False, "with_vector": False})
    check({p["id"] for p in page["result"]["points"]} == ids, "point id = số xác định từ doc_id (sha256), không thừa point lạ")
    _, again = step("docs_embed", run + "-again")
    check(again and again["upserted"] == 0 and again["deleted"] == 0, f"chạy lại docs_embed không đổi nguồn -> {again}")

    hits = search(QUESTION, "viewer")
    check(hits and hits[0][1] == "credit", f"viewer \"{QUESTION}\" -> {hits[:3]}")
    analyst_doc, admin_doc = scroll_one("analyst"), scroll_one("admin")
    for doc, below in ((analyst_doc, "viewer"), (admin_doc, "analyst")):
        if doc is None:
            check(False, "thiếu tài liệu để thử lọc vai trò")
            continue
        low = search(doc["title"], below, 10)
        high = search(doc["title"], doc["min_role"], 3)
        check(doc["doc_id"] not in [h[0] for h in low] and {h[2] for h in low} <= set(VISIBLE[below]),
              f"{below} tìm đúng tiêu đề {doc['doc_id']} (min_role={doc['min_role']}) -> không thấy; "
              f"min_role trả về {sorted({h[2] for h in low})}")
        check(doc["doc_id"] in [h[0] for h in high][:1],
              f"{doc['min_role']} cùng câu đó -> {doc['doc_id']} đứng đầu: {high[:2]}")

    lake = Lake()
    real_source = documents.SOURCE
    with tempfile.TemporaryDirectory() as tmp:
        try:
            changed = json.loads(json.dumps(source))
            target = next(d for d in changed if d["min_role"] == "viewer")
            target["content"] += " (bản sửa để kiểm thử)"
            removed = changed.pop()
            documents.SOURCE = Path(tmp) / "docs.json"
            documents.SOURCE.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
            out = run_all(lake)
            emb = out.get("docs_embed", {})
            check(out["docs_bronze"]["rows"] == 2 and emb.get("upserted") == 1 and emb.get("deleted") == 1
                  and emb.get("rows") == len(source) - 1,
                  f"sửa {target['id']} + xóa {removed['id']} -> bronze +{out['docs_bronze']['rows']} dòng, "
                  f"embed lại {emb.get('upserted')}, xóa {emb.get('deleted')} point, còn {emb.get('rows')}")

            bad = changed + [{"id": "DOC-CREDIT-99", "title": "Tài liệu sai", "category": "order",
                              "min_role": "root", "content": "x"}]
            documents.SOURCE.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            before = documents.qdrant("POST", "/points/count", {"exact": True})["result"]["count"]
            out = run_all(lake)
            after = documents.qdrant("POST", "/points/count", {"exact": True})["result"]["count"]
            violation = out.get("docs_contract", {}).get("contract_violation")
            check(violation and "docs_embed" not in out and after == before,
                  f"tài liệu sai contract -> {violation}, không embed, Qdrant giữ {after} point")
            try:
                documents.docs_embed(lake)
                check(False, "docs_embed phải từ chối Silver chưa đạt contract")
            except ContractViolation as e:
                check(True, f"gọi thẳng docs_embed khi Silver chưa đạt contract -> từ chối {e.args[0]}")
        finally:
            documents.SOURCE = real_source
    statuses = {s: step(s, run + "-restore") for s in ("docs_bronze", "docs_silver", "docs_contract", "docs_embed")}
    restored = documents.qdrant("POST", "/points/count", {"exact": True})["result"]["count"]
    check(all(c == 200 for c, _ in statuses.values()) and restored == len(source),
          f"chạy lại với file thật -> Qdrant về {restored} point (embed lại {statuses['docs_embed'][1]['upserted']})")

    failed = results.count(False)
    print(f"# {len(results) - failed}/{len(results)} PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
