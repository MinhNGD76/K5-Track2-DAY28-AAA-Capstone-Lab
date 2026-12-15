# TEAM

Mỗi người tự điền dòng của mình (họ tên, MSSV) bằng PR riêng, tài khoản GitHub của mình. PR đầu tiên này cũng là phép thử quy trình PR + review.

| Họ tên | MSSV | GitHub | Vai chính | Vai phụ (review chéo PR của) |
|---|---|---|---|---|
| Nguyễn Đình Minh | 2A202603898 | [MinhNGD76](https://github.com/MinhNGD76) | Trưởng nhóm: Platform + Observability + Tích hợp | Data |
| Nguyễn Nhật Minh | 2A202603745 | [NhMinh-2610](https://github.com/NhMinh-2610) | Data | Agent |
| Đặng Quang Duy | 2A202603984 | [duydang2k4](https://github.com/duydang2k4) | Gateway/Tools | Trưởng nhóm |
| Phạm Đức Vinh | 2A202603849 | [vindpd203](https://github.com/vindpd203) | Agent | Gateway/Tools |

## Phạm vi từng vai

- **Trưởng nhóm (Platform + Observability + Tích hợp)**: compose (+ `compose.dev-lite.yml`), `init-env`, Makefile, MinIO, Qdrant, Prometheus/SLO, Langfuse, bộ `make test`, tích hợp trên máy mạnh nhất, báo cáo, demo.
- **Data**: Postgres/vai trò, bộ sinh dữ liệu, Kafka/Debezium, pipeline Bronze -> Publish, contract/quarantine/lineage, Airflow.
- **Gateway/Tools**: vllm-embedding, LiteLLM, JWT dùng chung, docs -> Qdrant, 3 MCP server, LiteLLM `/mcp`, research-agent (A2A).
- **Agent**: tài liệu chính sách, agent-api, bộ nhớ, duyệt người, idempotency, sandbox, chống injection, Grafana dashboard.

Chi tiết từng việc nằm ở các issue GitHub (nhãn `role:*`, `cpN`); lộ trình và quy tắc chung ở issue #31.

## Quy trình làm việc

- **Nhánh**: `<tên-github-viết-thường>/<mô-tả>` hoặc `<vai>/<số-issue>-<mô-tả>`. Không push thẳng `main`.
- **PR**: ghi `Closes #N`, mô tả ngắn cái gì đổi và cách kiểm. Cần **1 approve** của người review chéo ở bảng trên (riêng `docs/CONVENTIONS.md`: cả 4 người).
- **Commit**: nhỏ, thông điệp nói rõ làm gì. Mỗi người commit bằng **tài khoản của chính mình** (email git phải nằm trong tài khoản GitHub, nếu không commit không được tính). Rubric nhóm chấm lịch sử PR/review cân bằng.
- **Bí mật**: không commit `.env`, `.llm.env`, khóa, token. Kiểm trước khi commit: `git check-ignore .env .llm.env models/x` phải in ra cả ba.
- **Xuống dòng**: repo dùng LF (`.gitattributes`). Trên Windows nên clone vào ổ WSL, không để dưới `/mnt/c`.
- **Bằng chứng**: mỗi checkpoint lưu đầu ra thật vào `evidence/cpN-*.txt`.
