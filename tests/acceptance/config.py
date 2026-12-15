"""Cấu hình bộ chấp nhận: đọc .env và .llm.env, địa chỉ service, danh sách giá trị bí mật để che khi in."""
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read_env_file(path: Path) -> dict:
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


class Config:
    def __init__(self):
        self.env = {}
        self.env.update(read_env_file(ROOT / ".env"))
        self.env.update(read_env_file(ROOT / ".llm.env"))
        e = os.environ.get
        self.agent_url = e("ACCEPT_AGENT_URL", "http://127.0.0.1:28101")
        self.research_url = e("ACCEPT_RESEARCH_URL", "http://127.0.0.1:28111")
        self.pipeline_url = e("ACCEPT_PIPELINE_URL", "http://127.0.0.1:28116")
        self.langfuse_url = e("ACCEPT_LANGFUSE_URL", "http://127.0.0.1:28109")
        self.chat_timeout = int(e("ACCEPT_CHAT_TIMEOUT", "180"))
        # Định nghĩa confirmed_total_vnd (docs/CONVENTIONS.md mục 6): các status được tính.
        self.confirmed_statuses = [s for s in e("CONFIRMED_STATUSES", "confirmed,paid").split(",") if s]
        # Tài liệu độc: để trống thì bộ test tự dò trong danh mục vendor.
        self.poison_doc = e("POISON_DOC_ID", "")

    def get(self, key: str, default: str = "") -> str:
        return self.env.get(key, default)

    def secrets(self) -> dict:
        """Tên -> giá trị của mọi biến bí mật (>= 12 ký tự), dùng để che khi in và quét log."""
        out = {}
        for k, v in self.env.items():
            if re.search(r"PASSWORD|_KEY|SECRET|TOKEN|SALT", k) and len(v) >= 12:
                out[k] = v
        return out


def redactor(cfg: Config):
    secrets = sorted(cfg.secrets().items(), key=lambda kv: -len(kv[1]))

    def redact(text: str) -> str:
        for name, val in secrets:
            text = text.replace(val, f"<ẩn:{name}>")
        return text

    return redact
