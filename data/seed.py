"""Emit a deterministic UTF-8 seed script for psql. SHA-256 goes to stderr."""
import argparse
import hashlib
import random
import sys
from datetime import datetime, timedelta, timezone
from itertools import product

REGIONS = ("Tây Bắc", "Đông Bắc", "Đồng bằng sông Hồng", "Bắc Trung Bộ",
           "Duyên hải Nam Trung Bộ", "Tây Nguyên", "Đông Nam Bộ", "Đồng bằng sông Cửu Long")
CAPS = {"sme": 400, "mid": 2_000, "enterprise": 10_000}  # million VND
SECTORS = ("Thương mại", "Vận tải", "Nông sản", "Cơ khí", "Xây dựng", "Bao bì", "Dệt may", "Nội thất")
BRANDS = ("An", "Bình", "Đông", "Hải", "Hòa", "Kim", "Long", "Minh", "Nam", "Tân")
SUFFIXES = ("Phát", "Thịnh", "Khang", "Việt", "Sơn", "Phú", "Lâm", "Thành")
REASONS = ("Nhập nguyên liệu", "Bổ sung vốn lưu động", "Mở rộng kho", "Tài trợ đơn hàng mới")
AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)


def generate(seed):
    rng = random.Random(seed)
    names = list(product(SECTORS, BRANDS, SUFFIXES))
    rng.shuffle(names)
    accounts, orders, requests = [], [], []

    def timestamp():
        return (AS_OF - timedelta(seconds=rng.randrange(90 * 86400))).isoformat()

    for i, (sector, brand, suffix) in enumerate(names[:200]):
        segment = rng.choice(tuple(CAPS))
        accounts.append((
            f"C-{1001 + i}", f"Công ty TNHH {sector} {brand} {suffix}",
            REGIONS[i % len(REGIONS)], segment,
            rng.choice(("active",) * 8 + ("paused", "pending")),
            rng.randint(20, CAPS[segment]) * 1_000_000, timestamp(),
        ))

    for i in range(2000):
        account = rng.choice(accounts)
        orders.append((
            f"O-{10001 + i}", account[0], rng.randint(1, CAPS[account[3]]) * 1_000_000,
            rng.choice(("draft", "confirmed", "paid")), timestamp(),
        ))

    for i in range(300):
        account = rng.choice(accounts)
        limit = min(5000, CAPS[account[3]])
        requests.append((
            f"R-{20001 + i}", account[0], rng.randint(1, limit) * 1_000_000,
            rng.choice(REASONS), rng.choice(("submitted", "approved", "rejected")),
            f"seed-{seed}-{i:04d}", timestamp(),
        ))
    return accounts, orders, requests


def script(seed):
    accounts, orders, requests = generate(seed)
    lines = [r"\set ON_ERROR_STOP on", "BEGIN;", "SET client_encoding = 'UTF8';"]
    for table, columns, rows in (
        ("crm.accounts", "id,display_name,region,segment,status,credit_vnd,updated_at", accounts),
        ("erp.orders", "id,account_id,amount_vnd,status,updated_at", orders),
        ("erp.credit_requests", "id,account_id,requested_vnd,reason,status,idempotency_key,updated_at", requests),
    ):
        stage = "seed_" + table.split(".")[1]
        lines.extend([
            f"CREATE TEMP TABLE {stage} ON COMMIT DROP AS SELECT {columns} FROM {table} WITH NO DATA;",
            f"COPY {stage} FROM STDIN;",
        ])
        # All fields are generated internally without tabs, newlines or backslashes.
        lines.extend("\t".join(map(str, row)) for row in rows)
        lines.append(r"\.")
        if table == "erp.credit_requests":
            lines.append("""
DO $$
BEGIN
    IF EXISTS (SELECT FROM seed_credit_requests s JOIN erp.credit_requests r USING (id)
               WHERE s.idempotency_key <> r.idempotency_key) THEN
        RAISE EXCEPTION 'Seed conflict. Use a fresh test database for a different seed.';
    END IF;
END $$;""")
        lines.append(f"INSERT INTO {table} ({columns}) SELECT * FROM {stage} ON CONFLICT (id) DO NOTHING;")
    lines.append("COMMIT;")
    return ("\n".join(lines) + "\n").encode("utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=28)
    payload = script(parser.parse_args().seed)
    sys.stdout.buffer.write(payload)
    print(hashlib.sha256(payload).hexdigest(), file=sys.stderr)
