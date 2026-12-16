# Capstone Day 28 · Trợ lý dữ liệu nội bộ (nhóm 4 người)

Trợ lý trả lời bằng tiếng Việt về khách hàng, đơn hàng, hạn mức tín dụng và chính sách nội bộ của một nhà phân phối thiết bị văn phòng. Trợ lý đề xuất nâng hạn mức nhưng chỉ ghi vào ERP sau khi người có quyền duyệt. Mọi số liệu đi qua dữ liệu thật (CRM/ERP -> CDC -> lakehouse Gold), có phân quyền, trace và metrics. Toàn bộ hệ chạy bằng Docker Compose trên một laptop.

Báo cáo: [submission/REPORT.md](submission/REPORT.md). Đặc tả gốc của khóa học: [docs/](docs/), [guides/PHASES.md](guides/PHASES.md), [tests/ACCEPTANCE.md](tests/ACCEPTANCE.md), [RUBRIC.md](RUBRIC.md).

![Tổng quan kiến trúc](assets/diagrams/overview.png)

## Yêu cầu máy

- Linux, macOS hoặc Ubuntu trên WSL2. Docker Engine hoặc Docker Desktop có Compose v2, cấp cho Docker **từ 12 GiB RAM và 6 CPU**. Hệ đầy đủ dùng khoảng 9 GiB RAM.
- Khoảng 25 GiB ổ trống cho image, mô hình embedding và volume.
- `git`, `make`, `curl`, Python 3.9 trở lên (bộ test chỉ dùng thư viện chuẩn).
- Một khóa API của nhà cung cấp mô hình có tool calling. Nhóm dùng `openrouter/anthropic/claude-haiku-5.5`; mọi nhà cung cấp LiteLLM hỗ trợ đều được.

## Chạy từ máy trống (8 lệnh)

```bash
git clone https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab.git
cd K5-Track2-DAY28-AAA-Capstone-Lab
printf 'LLM_API_KEY=%s\nLLM_MODEL=%s\n' '<khóa của bạn>' 'openrouter/anthropic/claude-haiku-5.5' > .llm.env
chmod 600 .llm.env
make up          # sinh .env, tải mô hình embedding nếu thiếu, build, chờ 25/25 service (lần đầu ~7 phút)
make test        # 10 case chấp nhận; ba lần liên tiếp: make test ARGS="--runs 3"
make verify      # kiểm từng chặng (scripts/verify.d/*)
make demo        # demo end-to-end, xem mục Demo bên dưới
```

`make up` gọi lại trên hệ đang chạy không làm hỏng gì. Đổi mô hình: sửa `LLM_MODEL` trong `.llm.env` rồi `make up`. Máy dưới 12 GiB: `make up-lite` (không Airflow, không Langfuse, embedding bằng TEI CPU), xem [docs/COMPOSE.md](docs/COMPOSE.md).

`.env` do `make up` tự sinh với mật khẩu ngẫu nhiên, không commit. Mật khẩu đăng nhập các giao diện nằm trong `.env`, theo tên biến ở bảng dưới.

## Bảng cổng

Mọi cổng chỉ bind `127.0.0.1`. Postgres, Kafka, ClickHouse, Redis, vllm-embedding và sandbox-runner không publish ra host.

| Cổng | Service | Dùng để | Đăng nhập |
|---|---|---|---|
| 28101 | agent-api | `/chat`, `/chat/resume`, `/tools/call`, `/health` | `POST /auth/login`, user `analyst` / `viewer`, mật khẩu `ANALYST_PASSWORD` / `VIEWER_PASSWORD` |
| 28102 | airflow | DAG `day28_data` (mỗi phút), `day28_documents` (10 phút) | |
| 28103 | minio | S3 API (bucket `lake`, `artifacts`, `langfuse`) | |
| 28104 | minio | Console | `MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD` |
| 28105 | grafana | Dashboard `day28-overview` (15 panel) | `admin` / `GRAFANA_ADMIN_PASSWORD` |
| 28106 | prometheus | Target, rule SLO, alert | |
| 28107 | qdrant | Collection `docs` (có API key) | `QDRANT_API_KEY` |
| 28108 | litellm | Gateway mô hình (`llm`, `embed`) và `/mcp` | `LITELLM_MASTER_KEY` |
| 28109 | langfuse-web | Trace `agent-chat` theo `sessionId` | `LANGFUSE_INIT_USER_EMAIL` / `LANGFUSE_INIT_USER_PASSWORD` |
| 28111 | research-agent | A2A (agent card, `message/send`) | |
| 28112 | mcp-data | `read_crm`, `read_erp`, `query_gold`, `get_lineage` | JWT |
| 28113 | mcp-knowledge | `search_documents`, `get_document` | JWT |
| 28114 | mcp-actions | `create_credit_request` (idempotent) | JWT |
| 28115 | connect | Debezium Connect REST | |
| 28116 | pipeline | API các bước Bronze -> Publish, `/publication` | `PIPELINE_TOKEN` |

Danh sách đầy đủ 25 service (22 chạy lâu dài, 3 chạy một lần rồi thoát), phiên bản image và giới hạn RAM: [docs/SERVICES.md](docs/SERVICES.md), [docs/COMPOSE.md](docs/COMPOSE.md).

## Lệnh Makefile

| Lệnh | Việc |
|---|---|
| `make up` / `make up-lite` | Dựng và chờ mọi service sẵn sàng |
| `make test` | Bộ chấp nhận 10 case, kèm kiểm trace Langfuse và log không chứa khóa. `ARGS="--only 1,4 -v"`, `ARGS="--runs 3"` |
| `make verify` | Chạy lần lượt `scripts/verify.d/*` |
| `make demo` | Đổi hạn mức trong CRM -> chờ Gold tăng phiên bản -> analyst hỏi -> đề xuất nâng hạn mức -> duyệt -> đối chiếu ERP -> trace Langfuse. `ARGS="--pause"` dừng trước mỗi bước |
| `make status`, `make logs S=<service>` | Trạng thái và log |
| `make stop` | Dừng, giữ dữ liệu |
| `make clean CONFIRM=1` | Xóa container và **mọi volume** |

## Demo

`make demo` sửa dữ liệu thật của hệ đang chạy: đổi hạn mức của một khách 10 triệu đồng (tăng, hoặc giảm nếu tăng sẽ vượt trần phân khúc) và tạo một yêu cầu nâng hạn mức `submitted`. Mọi số đối chiếu đều đọc độc lập với câu trả lời của agent (SQL trực tiếp và `/tools/call`). Script in `sessionId` và đường dẫn tới phiên trong Langfuse. Kết quả một lần chạy: [evidence/cp7-demo.txt](evidence/cp7-demo.txt).

Demo riêng phần dữ liệu (replay, delete, contract chặn publish, lineage) trên project Docker tạm: [docs/DATA-DEMO.md](docs/DATA-DEMO.md).

## Thành viên và vai trò

| Thành viên | GitHub | Vai chính | Review chéo PR của |
|---|---|---|---|
| Nguyễn Đình Minh (trưởng nhóm) | [MinhNGD76](https://github.com/MinhNGD76) | Platform, Observability, tích hợp: compose, `init-env`, Makefile, MinIO, Qdrant, Prometheus/SLO, Langfuse, bộ `make test`, báo cáo, demo | Data |
| Nguyễn Nhật Minh | [NhMinh-2610](https://github.com/NhMinh-2610) | Data: Postgres và vai trò, bộ sinh dữ liệu, Kafka/Debezium, pipeline Bronze -> Publish, contract, lineage, Airflow | Agent |
| Đặng Quang Duy | [duydang2k4](https://github.com/duydang2k4) | Gateway/Tools: vllm-embedding, LiteLLM, JWT, tài liệu -> Qdrant, 3 MCP server, LiteLLM `/mcp`, research-agent (A2A) | Trưởng nhóm |
| Phạm Đức Vinh | [vindpd203](https://github.com/vindpd203) | Agent: tài liệu chính sách, agent-api, bộ nhớ, duyệt người, idempotency, sandbox, chống injection, Grafana dashboard | Gateway/Tools |

Quy trình làm việc và phạm vi từng vai: [TEAM.md](TEAM.md). Giao ước chung (tên biến, công cụ, quyền): [docs/CONVENTIONS.md](docs/CONVENTIONS.md). Sự cố hay gặp: [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
