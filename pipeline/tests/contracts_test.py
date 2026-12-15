import json
import sys
import duckdb
import pyarrow as pa
from quality import evaluate

docs = json.load(sys.stdin)
with duckdb.connect() as db:
    db.register("documents", pa.Table.from_pylist(docs))
    results = evaluate(db, "documents")
    assert results and not any(results.values()), results
    print(len(docs), "valid documents")
    docs[0]["min_role"] = "root"
    docs[1]["title"] = ""
    docs.append(docs[2])
    db.register("documents", pa.Table.from_pylist(docs))
    errors = {k: v for k, v in evaluate(db, "documents").items() if v}
    assert len(errors) == 3, errors
    print("Detected invalid role, blank title and duplicate id:", errors)
