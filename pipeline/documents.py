"""DAG tài liệu (issue #15): JSON chính sách -> Bronze -> Silver -> contract -> embed -> Qdrant `docs`.

- docs_bronze: đọc file JSON (#10). Tài liệu mới hoặc đổi nội dung (revision = SHA-256 của bản ghi) được nối vào
  `bronze/documents`. Tài liệu biến khỏi file được nối một dòng `deleted=true`. Không đổi gì -> không ghi.
- docs_silver: bản mới nhất theo `id`, bỏ tài liệu đã xóa -> `silver/documents` (chỉ ghi khi khác bản trước).
- docs_contract: 7 quy tắc trong contracts/documents.yaml. Vi phạm -> 422, Airflow không retry, không embed.
- docs_embed: chỉ nhận đúng phiên bản Silver đã đạt contract. Collection `docs` 384 chiều cosine, payload index
  doc_id/category/min_role. Embed qua LiteLLM alias `embed` theo lô 16, kiểm số chiều. Point id là số xác định từ
  doc_id; chỉ embed lại tài liệu có revision khác; xóa mọi point không còn trong Silver.

Mô hình embed của bản lite (TEI) chỉ nhận 128 token mỗi đầu vào: tài liệu được chia đoạn theo câu, mỗi đoạn kèm
tiêu đề; vector của tài liệu là trung bình các vector đoạn rồi chuẩn hóa. Mỗi tài liệu vẫn đúng một point.
"""
import hashlib
import json
import math
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import duckdb
import pyarrow as pa

from quality import ContractViolation, evaluate

SOURCE = Path(os.getenv("DOCS_PATH", "/app/data/documents/policies.json"))
FIELDS = ("id", "title", "category", "min_role", "content")
BRONZE, SILVER = "bronze/documents", "silver/documents"
APPROVED = "checkpoints/docs_approved.json"
LITELLM_URL = os.getenv("LITELLM_URL", "http://litellm:4000").rstrip("/")
QDRANT_URL = os.getenv("QDRANT_URL", "http://qdrant:6333").rstrip("/")
COLLECTION = os.getenv("QDRANT_COLLECTION", "docs")
EMBED_DIM = int(os.getenv("EMBED_DIM", "384"))
BATCH = 16
CHUNK_CHARS = int(os.getenv("DOCS_CHUNK_CHARS", "280"))  # ~80-110 token tiếng Việt, dưới trần 128 kể cả tiêu đề
PAYLOAD_INDEX = ("doc_id", "category", "min_role")

BRONZE_SCHEMA = pa.schema([
    ("id", pa.string()), ("title", pa.string()), ("category", pa.string()), ("min_role", pa.string()),
    ("content", pa.string()), ("revision", pa.string()), ("deleted", pa.bool_()),
    ("ingested_at", pa.timestamp("us", tz="UTC")),
])


# ---------------------------------------------------------------- Bronze
def revision(doc):
    return hashlib.sha256(json.dumps({f: doc.get(f) for f in FIELDS}, ensure_ascii=False,
                                     sort_keys=True).encode()).hexdigest()


def latest_bronze(lake):
    """{id: (revision, deleted)} của dòng mới nhất mỗi tài liệu trong Bronze."""
    table = lake.read(BRONZE)
    if table is None:
        return {}
    with duckdb.connect(config={"threads": 2}) as db:
        db.register("bronze", table)
        rows = db.execute("SELECT id, revision, deleted FROM bronze "
                          "QUALIFY row_number() OVER (PARTITION BY id ORDER BY ingested_at DESC) = 1").fetchall()
    return {i: (r, d) for i, r, d in rows}


def docs_bronze(lake):
    docs = json.loads(SOURCE.read_text(encoding="utf-8"))
    if not isinstance(docs, list):
        raise ValueError(f"{SOURCE} phải là mảng JSON")
    now = datetime.now(timezone.utc)
    known = latest_bronze(lake)
    rows, present = [], set()
    for doc in docs:
        doc_id = doc.get("id")  # contract kiểm định dạng; ở đây chỉ cần làm khóa
        present.add(doc_id)
        rev = revision(doc)
        if known.get(doc_id) != (rev, False):
            rows.append({**{f: doc.get(f) for f in FIELDS}, "revision": rev, "deleted": False, "ingested_at": now})
    # Silver keeps one revision per ID, so duplicates in one source snapshot
    # must be rejected before the append, even when a revision is unchanged.
    duplicates = len(docs) - len(present)
    if duplicates:
        failed = {"documents_unique": duplicates}
        report = {"step": "docs_bronze", "source_documents": len(docs), "failed": failed}
        report_id = str(uuid4())
        lake.put(f"contracts/docs-{report_id}.json", report)
        lake.put(f"quarantine/contract/docs-{report_id}.json", report)
        raise ContractViolation(failed)
    for doc_id, (rev, deleted) in known.items():
        if doc_id not in present and not deleted:
            rows.append({"id": doc_id, "title": None, "category": None, "min_role": None, "content": None,
                         "revision": rev, "deleted": True, "ingested_at": now})
    if rows:
        lake.write(BRONZE, pa.Table.from_pylist(rows, schema=BRONZE_SCHEMA), "append")
    return {"changed": bool(rows), "rows": len(rows), "source_documents": len(docs)}, {BRONZE: len(rows)}


# ---------------------------------------------------------------- Silver
def docs_silver(lake):
    bronze = lake.read(BRONZE)
    if bronze is None:
        raise RuntimeError("Bronze documents has not been initialized")
    with duckdb.connect(config={"threads": 2}) as db:
        db.register("bronze", bronze)
        rows = db.execute("""
            WITH ranked AS (
                SELECT *, row_number() OVER (PARTITION BY id ORDER BY ingested_at DESC) AS rank_id FROM bronze
            )
            SELECT id, title, category, min_role, content, revision FROM ranked
            WHERE rank_id = 1 AND NOT deleted ORDER BY id
        """).fetch_arrow_table()
    previous = lake.read(SILVER)
    changed = previous is None or not rows.equals(previous.cast(rows.schema))
    if changed:
        lake.write(SILVER, rows, "overwrite")
    return {"changed": changed, "rows": len(rows)}, {SILVER: len(rows)}


# ---------------------------------------------------------------- contract
def docs_contract(lake):
    delta = lake.delta(SILVER)
    version = delta.version()
    with duckdb.connect(config={"threads": 2}) as db:
        db.register("documents", delta.to_pyarrow_table())
        checks = evaluate(db, "documents")
    failed = {name: n for name, n in checks.items() if n}
    report_id = str(uuid4())
    report = {"silver_documents_version": version, "checks": checks, "failed": failed}
    lake.put(f"contracts/docs-{report_id}.json", report)
    if failed:
        lake.put(f"quarantine/contract/docs-{report_id}.json", report)
        raise ContractViolation(failed)
    lake.put(APPROVED, {"silver_documents_version": version})
    return {"ok": True, "checks": len(checks), "changed": True}, {f"contracts/docs-{report_id}.json": 1}


# ---------------------------------------------------------------- HTTP (stdlib, không thêm thư viện)
class HttpError(RuntimeError):
    def __init__(self, status, url):
        super().__init__(f"HTTP {status} từ {url.split('?')[0]}")
        self.status = status


def http(method, url, body=None, headers=None, timeout=60):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"null")
    except urllib.error.HTTPError as e:
        raise HttpError(e.code, url) from None


def qdrant(method, path, body=None):
    return http(method, f"{QDRANT_URL}/collections/{COLLECTION}{path}", body,
                {"api-key": os.environ["QDRANT_API_KEY"]})


def _embed_batch(texts):
    res = http("POST", f"{LITELLM_URL}/v1/embeddings", {"model": "embed", "input": texts},
               {"Authorization": "Bearer " + os.environ["LITELLM_KEY_PIPELINE"]}, timeout=120)
    vectors = [d["embedding"] for d in sorted(res["data"], key=lambda d: d["index"])]
    for v in vectors:
        if len(v) != EMBED_DIM:
            raise ValueError(f"vector embed có {len(v)} chiều, cần {EMBED_DIM}")
    return vectors


def _embed_one(text):
    """Một đoạn vượt trần token (TEI trả 413) được chia đôi, lấy trung bình hai nửa."""
    try:
        return _embed_batch([text])[0]
    except HttpError as e:
        if e.status not in (400, 413) or len(text) < 40:
            raise
        return mean([_embed_one(part) for part in halves(text)])


def embed(texts):
    """Vector cho từng đoạn, gửi theo lô 16; lô bị từ chối vì quá dài thì gửi lại từng đoạn."""
    out = []
    for i in range(0, len(texts), BATCH):
        batch = texts[i:i + BATCH]
        try:
            out.extend(_embed_batch(batch))
        except HttpError as e:
            if e.status not in (400, 413):
                raise
            out.extend(_embed_one(t) for t in batch)
    return out


def halves(text):
    cut = text.rfind(" ", 0, len(text) // 2 + 1)
    cut = cut if cut > 0 else len(text) // 2
    return [text[:cut].strip(), text[cut:].strip()]


def mean(vectors):
    v = [sum(x) / len(vectors) for x in zip(*vectors)]
    norm = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / norm for x in v]


def chunks(doc):
    """Chia nội dung theo câu thành đoạn <= CHUNK_CHARS ký tự, mỗi đoạn kèm tiêu đề để giữ ngữ cảnh."""
    sentences = [s for s in re.split(r"(?<=[.!?;:])\s+", doc["content"].strip()) if s]
    parts, current = [], ""
    for s in sentences:
        if current and len(current) + 1 + len(s) > CHUNK_CHARS:
            parts.append(current)
            current = s
        else:
            current = f"{current} {s}".strip()
    if current:
        parts.append(current)
    return [f"{doc['title']}\n{p}" for p in parts] or [doc["title"]]


def point_id(doc_id):
    """Số nguyên không âm 63 bit, xác định từ doc_id."""
    return int(hashlib.sha256(doc_id.encode()).hexdigest()[:15], 16)


# ---------------------------------------------------------------- embed -> Qdrant
def ensure_collection():
    try:
        info = qdrant("GET", "")["result"]
    except HttpError as e:
        if e.status != 404:
            raise
        qdrant("PUT", "", {"vectors": {"size": EMBED_DIM, "distance": "Cosine"}})
        info = qdrant("GET", "")["result"]
    vectors = info["config"]["params"]["vectors"]
    if vectors.get("size") != EMBED_DIM or vectors.get("distance") != "Cosine":
        raise ValueError(f"collection `{COLLECTION}` có cấu hình {vectors}, cần {EMBED_DIM} chiều Cosine")
    have = set(info.get("payload_schema", {}))
    for field in PAYLOAD_INDEX:
        if field not in have:
            qdrant("PUT", "/index?wait=true", {"field_name": field, "field_schema": "keyword"})


def existing_points():
    """{point id: revision} của mọi point đang có."""
    points, offset = {}, None
    while True:
        page = qdrant("POST", "/points/scroll", {"limit": 256, "offset": offset, "with_vector": False,
                                                 "with_payload": ["revision"]})["result"]
        for p in page["points"]:
            points[p["id"]] = (p.get("payload") or {}).get("revision")
        offset = page.get("next_page_offset")
        if offset is None:
            return points


def docs_embed(lake):
    approved = (lake.get(APPROVED) or {}).get("silver_documents_version")
    delta = lake.delta(SILVER)
    if approved != delta.version():
        raise ContractViolation({"silver_documents_not_approved": 1})
    docs = delta.to_pyarrow_table().to_pylist()
    ensure_collection()
    current = existing_points()
    wanted = {point_id(d["id"]): d for d in docs}
    todo = [d for pid, d in wanted.items() if current.get(pid) != d["revision"]]

    texts, owners = [], []
    for d in todo:
        for text in chunks(d):
            texts.append(text)
            owners.append(d["id"])
    vectors = embed(texts) if texts else []
    by_doc = {}
    for doc_id, v in zip(owners, vectors):
        by_doc.setdefault(doc_id, []).append(v)
    points = [{"id": point_id(d["id"]), "vector": mean(by_doc[d["id"]]),
               "payload": {"doc_id": d["id"], "title": d["title"], "category": d["category"],
                           "min_role": d["min_role"], "content": d["content"], "revision": d["revision"]}}
              for d in todo]
    for i in range(0, len(points), 64):
        qdrant("PUT", "/points?wait=true", {"points": points[i:i + 64]})
    stale = [pid for pid in current if pid not in wanted]
    if stale:
        qdrant("POST", "/points/delete?wait=true", {"points": stale})
    total = qdrant("POST", "/points/count", {"exact": True})["result"]["count"]
    if total != len(wanted):
        raise RuntimeError(f"Qdrant có {total} point, Silver có {len(wanted)} tài liệu")
    result = {"changed": bool(points or stale), "upserted": len(points), "deleted": len(stale),
              "chunks": len(texts), "rows": total}
    return result, {"qdrant/docs": len(points)}
