"""Đọc Postgres độc lập với agent: chạy psql trong container postgres (không cần mở cổng ra host)."""
import subprocess

from tests.acceptance.config import ROOT

SEP = "\x1f"


def q(value: str) -> str:
    """Trích dẫn chuỗi cho SQL (giá trị do chính bộ test sinh ra)."""
    return "'" + str(value).replace("'", "''") + "'"


class Db:
    def __init__(self, dbname="capstone", user="postgres", service="postgres"):
        self.dbname, self.user, self.service = dbname, user, service

    def rows(self, sql: str):
        r = subprocess.run(
            ["docker", "compose", "exec", "-T", self.service, "psql", "-X", "-U", self.user, "-d", self.dbname,
             "-At", "-F", SEP, "-v", "ON_ERROR_STOP=1", "-c", sql],
            cwd=ROOT, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"psql lỗi: {r.stderr.strip()[:300]}")
        return [line.split(SEP) for line in r.stdout.splitlines() if line != ""]

    def one(self, sql: str):
        rs = self.rows(sql)
        return rs[0] if rs else None

    def count(self, sql: str) -> int:
        row = self.one(sql)
        return int(row[0]) if row else 0

    def ping(self) -> bool:
        try:
            return self.one("select 1") == ["1"]
        except Exception:
            return False
