import base64
import json
import os
import re
import time

import pyarrow as pa
from confluent_kafka import Consumer, TopicPartition
from prometheus_client import Counter, Gauge

from lake import TOPICS

DELAY = Gauge("day28_pipeline_cdc_delay_seconds", "Age of latest CDC event at ingestion")
BAD = Counter("day28_pipeline_contract_failures", "Malformed CDC envelopes")
SCHEMA = pa.schema([("topic", pa.string()), ("offset_id", pa.int64()), ("key_id", pa.string()),
                    ("op", pa.string()), ("after_json", pa.string()), ("source_ms", pa.int64())])


def batch(offsets):
    """#9 provisions one partition per topic. Never commit Kafka consumer offsets."""
    client = Consumer({"bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:9092"),
                       "group.id": "day28-bronze", "enable.auto.commit": False,
                       "auto.offset.reset": "error", "allow.auto.create.topics": False})
    try:
        partitions = []
        ends = {}
        metadata = client.list_topics(timeout=10).topics
        for topic in TOPICS:
            if topic not in metadata:
                raise RuntimeError(f"Missing CDC topic {topic}")
            if set(metadata[topic].partitions) != {0}:
                raise RuntimeError(f"Expected one partition for {topic}")
            low, high = client.get_watermark_offsets(TopicPartition(topic, 0), timeout=5)
            start = offsets.get(topic, -1) + 1
            if not low <= start <= high:
                raise RuntimeError(f"Offset gap or reset in {topic}")
            if start < high:
                partitions.append(TopicPartition(topic, 0, start))
                ends[topic] = high
        if not partitions:
            return
        client.assign(partitions)
        deadline = time.monotonic() + 15
        remaining = 10000
        while ends and remaining:
            if time.monotonic() >= deadline:
                raise TimeoutError("Incomplete Kafka batch")
            msg = client.poll(0.5)
            if msg is None:
                continue
            if msg.error():
                raise RuntimeError(str(msg.error()))
            topic = msg.topic()
            if topic not in ends or msg.offset() >= ends[topic]:
                continue
            yield msg
            remaining -= 1
            if msg.offset() + 1 == ends[topic]:
                del ends[topic]
    finally:
        client.close()


def decode(msg):
    topic = msg.topic()
    key = json.loads(msg.key())["id"]
    if not re.fullmatch(TOPICS[topic] + r"-[0-9]+", key):
        raise ValueError("Invalid key")
    if msg.value() is None:
        return None  # Kafka tombstone follows the actual Debezium delete.
    event = json.loads(msg.value())
    op, after = event["op"], event["after"]
    source = event["source"]
    ts = source["ts_ms"]
    if (op not in ("r", "c", "u", "d") or type(ts) is not int or not 0 <= ts < 2**63
            or f"vin.{source['schema']}.{source['table']}" != topic):
        raise ValueError("Invalid source or operation")
    if op == "d":
        if after is not None:
            raise ValueError("Unexpected delete payload")
    elif not isinstance(after, dict) or after.get("id") != key:
        raise ValueError("Inconsistent row")
    return dict(topic=topic, offset_id=msg.offset(), key_id=key, op=op,
                after_json=json.dumps(after) if after else None, source_ms=ts)


def bronze(lake):
    skipped = lake.skipped_offsets()
    prior_skipped = skipped.copy()
    offsets = skipped.copy()
    previous = lake.read("bronze/cdc", ["topic", "offset_id"])
    if previous is not None:
        for row in previous.group_by("topic").aggregate([("offset_id", "max")]).to_pylist():
            topic = row["topic"]
            offsets[topic] = max(offsets.get(topic, -1), row["offset_id_max"])
    rows = []
    bad = 0
    for msg in batch(offsets):
        try:
            row = decode(msg)
        except (KeyError, TypeError, ValueError, OverflowError):
            lake.put(f"quarantine/cdc/{msg.topic()}/{msg.offset()}.json", {
                "topic": msg.topic(), "offset": msg.offset(),
                "key_b64": base64.b64encode(msg.key() or b"").decode(),
                "value_b64": base64.b64encode(msg.value() or b"").decode()})
            BAD.inc()
            bad += 1
            row = None
        if row is None:
            skipped[msg.topic()] = msg.offset()
        else:
            rows.append(row)
    if rows:
        lake.write("bronze/cdc", pa.Table.from_pylist(rows, schema=SCHEMA), "append")
        DELAY.set(max(0, time.time() - max(r["source_ms"] for r in rows) / 1000))
    # A trailing tombstone or malformed record is not present in Delta. Advance
    # this cursor only AFTER append, so a failed write cannot skip valid rows.
    if skipped != prior_skipped:
        lake.put("checkpoints/skipped.json", skipped)
    return {"changed": bool(rows), "rows": len(rows), "quarantined": bad}, {"bronze/cdc": len(rows)}
