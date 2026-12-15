import json
import sys
import duckdb
import pyarrow as pa
from quality import evaluate

if len(sys.argv) > 1:
    with open(sys.argv[1], encoding="utf-8") as file:
        docs = json.load(file)
else:
    docs = json.load(sys.stdin)
with duckdb.connect() as db:
    db.register("documents", pa.Table.from_pylist(docs))
    results = evaluate(db, "documents")
    assert results and not any(results.values()), results
    print(len(docs), "valid documents")
    docs[3]["id"] = "wrong-format"
    docs[4]["category"] = "order" if docs[4]["category"] != "order" else "credit"
    docs[0]["min_role"] = "root"
    docs[1]["title"] = ""
    docs.append(docs[2])
    db.register("documents", pa.Table.from_pylist(docs))
    errors = {k: v for k, v in evaluate(db, "documents").items() if v}
    assert errors == {"documents_unique": 1, "documents_required": 1, "documents_role": 1,
                      "documents_id": 1, "documents_group": 1}, errors
    print("Detected invalid fixtures:", errors)
