# Giao ước chung của nhóm

Để 4 người code độc lập mà vẫn khớp khi ghép. Nguồn gốc: [SERVICES](SERVICES.md), [API-SPEC](API-SPEC.md), [ARCHITECTURE](ARCHITECTURE.md). Mục nào ghi **[chờ chốt: tên]** là đề xuất, người đó xác nhận trong review PR này. Muốn đổi giao ước sau khi merge: mở PR sửa file này, cả 4 người review.

## 1. Service, cổng, mạng, profile

**Hostname trong compose = tên service ở cột đầu.** Service tự build lắng nghe **trong container cùng số cổng với cổng host** (281xx) để khỏi nhầm. Service dựng từ image bên thứ ba giữ cổng mặc định. Mọi cổng publish đều dạng `127.0.0.1:<host>:<container>`. Cổng 28110 để dành.

| Service | Profile | Cổng trong container | Cổng host | Mạng |
|---|---|---|---|---|
| postgres | core | 5432 | không | core, agents |
| kafka | core | 9092 | không | core |
| minio | core | 9000 (API), 9001 (console) | 28103, 28104 | core |
| minio-init (chạy 1 lần) | core | | | core |
| qdrant | core | 6333 | 28107 | core, agents |
| connect | data | 8083 | 28115 | core |
| register-cdc (chạy 1 lần) | data | | | core |
| airflow, airflow-scheduler | full | 8080 | 28102 | core |
| pipeline | data | 28116 | 28116 | core, agents |
| vllm-embedding | full | 8000 | không | models |
| tei-embedding (chỉ trong `compose.dev-lite.yml`) | lite | 8000 (alias mạng `vllm-embedding`) | không | models |
| litellm | agents | 4000 | 28108 | agents, obs, models |
| mcp-data | agents | 28112 | 28112 | agents |
| mcp-knowledge | agents | 28113 | 28113 | agents |
| mcp-actions | agents | 28114 | 28114 | agents |
| research-agent | agents | 28111 | 28111 | agents |
| sandbox-runner | agents | 28117 (nội bộ) | không | sandbox |
| agent-api | agents | 28101 | 28101 | agents, obs, sandbox |
| clickhouse | full | 8123, 9000 | không | obs |
| redis | full | 6379 | không | obs |
| langfuse-web | full | 3000 | 28109 | obs, core |
| langfuse-worker | full | 3030 | không | obs, core |
| prometheus | observability | 9090 | 28106 | obs + mọi mạng khác để scrape |
| grafana | observability | 3000 | 28105 | obs |

Ghi chú:

- Mạng: `core` = core-net, `agents` = agents-net, `obs` = obs-net, `sandbox` = sandbox-net (`internal: true`), `models` = mạng nội bộ chỉ có LiteLLM và vllm-embedding. Nếu một service cần gọi service ở mạng khác thì **thêm mạng cho nó**, và sửa bảng này trong cùng PR.
- sandbox-runner nghe cổng 28117 (không publish). Cổng này chưa có trong SERVICES.md vì không publish ra host.
- Mỗi service có đúng một nhóm profile: `core`, `data`, `agents`, `observability`; service nặng (airflow, vllm-embedding, clickhouse, redis, langfuse-*) chỉ ở `full`; `lite` dành cho thay thế nhẹ. `make up` bật `core,data,agents,observability,full`; máy yếu bỏ `full`, thêm `lite`. Chi tiết, mẫu service và ngân sách RAM: [COMPOSE](COMPOSE.md). Compose chia theo file `compose.<vai>.yml`, mỗi người chỉ sửa file của mình.
- Mọi service: image **ghim phiên bản** (tag trong SERVICES.md), `mem_limit`, `restart: unless-stopped`, healthcheck (image không có curl như MinIO, Qdrant: dùng `bash` với `/dev/tcp`, xem `compose.core.yml`). Service chạy một lần phải thoát mã 0 và **không** dùng `compose up --wait`.
- Dữ liệu bền nằm trong named volume của project `vin-day28`, không bind mount vào repo (ngoại lệ: `./models` chỉ đọc cho vllm-embedding).
- `compose.dev-lite.yml` chỉ là override cho máy yếu: bỏ Airflow, Langfuse, ClickHouse; `embed` trỏ tới TEI CPU 384 chiều. Alias `embed`, tên service và cổng giữ nguyên để code không phải biết mình chạy bản nào.

## 2. Biến môi trường

- `scripts/init-env` sinh `.env` từ `.env.example`: biến để trống là bí mật, sinh ngẫu nhiên >= 24 ký tự; biến có sẵn giá trị là không bí mật. Quy tắc dạng: `LITELLM_KEY_*` = `sk-` + hex, `LANGFUSE_INIT_PROJECT_PUBLIC_KEY` = `pk-lf-` + hex, `LANGFUSE_INIT_PROJECT_SECRET_KEY` = `sk-lf-` + hex, `LANGFUSE_ENCRYPTION_KEY` = 64 hex. Không ghi đè `.env` đã có.
- **Không** dùng `env_file: .env` cho cả service. Compose đọc `.env` để thay thế biến, và mỗi service chỉ khai báo trong `environment:` những biến nó cần (bảng dưới). Mục đích: một service bị khai thác không đọc được bí mật của service khác.
- Khóa mô hình ở file riêng `.llm.env` (quyền 600, gitignored) với 2 biến bắt buộc `LLM_API_KEY` và `LLM_MODEL` (dạng LiteLLM `<nhà cung cấp>/<mô hình>`, mô hình phải có tool calling), tùy chọn `LLM_API_BASE`. **Chỉ `litellm`** nạp file này (`env_file: .llm.env`); `litellm/config.yaml` tham chiếu bằng `os.environ/LLM_API_KEY`. Hai biến `LLM_*` không nằm trong `.env.example`.

| Biến (`.env`) | Ai đọc | Ghi chú |
|---|---|---|
| `PG_ADMIN_PASSWORD` | postgres (+ script init) | siêu người dùng `postgres`, chỉ script khởi tạo dùng |
| `CDC_PASSWORD` | postgres init, connect/register-cdc | vai trò `cdc` |
| `INGEST_DB_PASSWORD` | postgres init, pipeline | vai trò `ingest` |
| `APP_DB_PASSWORD` | postgres init, mcp-data, mcp-actions | vai trò `agent_app`: đọc CRM/ERP/serving, chỉ INSERT `erp.credit_requests` |
| `AIRFLOW_DB_PASSWORD` | postgres init, airflow, airflow-scheduler | db `airflow` |
| `LITELLM_DB_PASSWORD` | postgres init, litellm | db `litellm` |
| `LANGFUSE_DB_PASSWORD` | postgres init, langfuse-web, langfuse-worker | db `langfuse` |
| `AGENT_DB_PASSWORD` | postgres init, agent-api | vai trò `agent_state`, db `agent` |
| `MINIO_ROOT_USER` (không bí mật), `MINIO_ROOT_PASSWORD` | minio, minio-init, pipeline, langfuse-web, langfuse-worker | bucket `lake`, `artifacts`, `langfuse` |
| `QDRANT_API_KEY` | qdrant, pipeline, mcp-knowledge, prometheus | header `api-key` |
| `LITELLM_MASTER_KEY` | litellm, script khởi tạo virtual key | không đưa cho service khác |
| `LITELLM_KEY_AGENT_API` | agent-api | alias `llm`, ngân sách tham khảo 1,0 USD |
| `LITELLM_KEY_RESEARCH` | research-agent | alias `llm`, ngân sách tham khảo 0,5 USD |
| `LITELLM_KEY_PIPELINE` | pipeline | alias `embed` |
| `LITELLM_KEY_MCP_KNOWLEDGE` | mcp-knowledge | alias `embed` |
| `JWT_SECRET` | agent-api, mcp-data, mcp-knowledge, mcp-actions, research-agent | một bí mật chung cho HS256 |
| `PIPELINE_TOKEN` | pipeline; Airflow và mcp-data khi gọi pipeline | bearer |
| `SANDBOX_TOKEN` | sandbox-runner, agent-api | bearer |
| `A2A_TOKEN` | research-agent, agent-api | bearer |
| `ANALYST_PASSWORD`, `VIEWER_PASSWORD` | agent-api | tài khoản `analyst`, `viewer` cho `/auth/login` |
| `REDIS_PASSWORD` | redis, langfuse-web, langfuse-worker | |
| `CLICKHOUSE_PASSWORD` | clickhouse, langfuse-web, langfuse-worker | |
| `LANGFUSE_NEXTAUTH_SECRET`, `LANGFUSE_SALT`, `LANGFUSE_ENCRYPTION_KEY` | langfuse-web, langfuse-worker | |
| `LANGFUSE_INIT_USER_EMAIL`, `LANGFUSE_INIT_USER_PASSWORD` | langfuse-web | tạo org/project/user lúc khởi động, không bấm tay |
| `LANGFUSE_INIT_PROJECT_PUBLIC_KEY`, `LANGFUSE_INIT_PROJECT_SECRET_KEY` | langfuse-web; agent-api và litellm (gửi trace) | |
| `GRAFANA_ADMIN_PASSWORD` | grafana | |

Tên database và vai trò Postgres: `capstone` (CRM/ERP/serving), `airflow`, `litellm`, `langfuse`, `agent`; vai trò `cdc`, `ingest`, `agent_app`, `airflow`, `litellm`, `langfuse`, `agent_state` (theo SERVICES.md). Tên biến mới cần thêm: sửa `.env.example` và bảng này trong cùng PR.

Log và trace **không** được chứa giá trị của bất kỳ biến bí mật nào ở trên (bộ `make test` quét).

## 3. JWT và phân quyền

- HS256, `iss = "vin-day28"`, claims `sub`, `role`, `iat`, `exp`. Bắt buộc có `exp`, `sub`, `role`. Cấm thuật toán `none`. `role` ∈ {`viewer`, `analyst`, `admin`, `research`}, ngoài tập này là Forbidden.
- TTL: token đăng nhập của người dùng 3600 s; token role `research` do research-agent tự cấp cho chính nó 120 s, ký mới cho từng tác vụ (`day28_auth.RESEARCH_TTL_S`).
- Mô-đun ký/kiểm JWT dùng chung và bảng `TOOL_ROLES` do Gateway/Tools viết (issue #11), mọi service Python import cùng một bản. Agent-api kiểm vai trò trước khi gọi, **từng** MCP server kiểm lại.
- Trên LiteLLM, tên server MCP dùng **gạch dưới**: `mcp_data`, `mcp_knowledge`, `mcp_actions` (LiteLLM v1.111 từ chối tên có `-`). Hostname compose vẫn là `mcp-data`, `mcp-knowledge`, `mcp-actions`. Tool qua gateway có tên `<server>-<tool>`, ví dụ `mcp_data-read_crm`.
- JWT người dùng đi qua LiteLLM `/mcp` bằng header `x-mcp-<tên server trên LiteLLM>-authorization: Bearer <jwt>`, ví dụ `x-mcp-mcp_data-authorization`; LiteLLM chuyển tiếp thành `Authorization` tới đúng server đó. Dạng gạch ngang (`x-mcp-mcp-data-authorization`) **không** được LiteLLM chuyển tiếp. Khi gọi thẳng MCP server (không qua LiteLLM), server nhận `Authorization` hoặc cả hai dạng header trên. Virtual key chỉ thấy các server trong `object_permission.mcp_servers` của nó (`litellm/init-keys.sh`).
- Tài liệu có `min_role` theo thứ tự viewer < analyst < admin; role `research` được coi ngang `analyst` khi lọc tài liệu (`day28_auth.doc_roles_for`).

`TOOL_ROLES` (từ API-SPEC):

| Công cụ | Vai trò được gọi |
|---|---|
| `describe_dataset` | viewer, analyst, admin, research |
| `read_crm` | viewer, analyst, admin |
| `read_erp` | analyst, admin |
| `query_gold` | viewer, analyst, admin |
| `get_lineage` | viewer, analyst, admin |
| `search_documents`, `get_document` | viewer, analyst, admin, research |
| `create_credit_request` | analyst, admin |
| `run_python` | viewer, analyst, admin |
| `ask_research_agent` | analyst, admin |

Tên công cụ trong `tool_calls` và nhãn metric là **tên ngắn** (`read_crm`, không phải `mcp_data-read_crm`).

## 4. Token nội bộ và virtual key

- `PIPELINE_TOKEN`, `SANDBOX_TOKEN`, `A2A_TOKEN` gửi dạng `Authorization: Bearer <token>`, so sánh **hằng thời gian** (`hmac.compare_digest`). `/health`, `/metrics`, agent card công khai.
- Virtual key LiteLLM: giá trị lấy từ `.env`, một job khởi tạo của LiteLLM đăng ký các khóa đó qua `/key/generate` (truyền sẵn giá trị khóa) với `max_budget` và danh sách alias được dùng. Service dùng khóa của mình, không dùng `LITELLM_MASTER_KEY`. Trong container, mọi service gọi LiteLLM đọc khóa của mình ra biến `LITELLM_API_KEY` và địa chỉ `LITELLM_BASE_URL=http://litellm:4000`.

## 5. Metric

Tên cố định (theo API-SPEC) và service phát ra. Giá trị nhãn do giao ước này chốt để Prometheus/Grafana/SLO khớp.

| Metric | Phát ra bởi | Nhãn / giá trị |
|---|---|---|
| `day28_agent_chats_total{outcome}` | agent-api | `ok`, `approval_required`, `error` |
| `day28_agent_chat_seconds` (histogram) | agent-api | cả lượt chat |
| `day28_agent_tool_denied_total{tool,role}` | agent-api | `tool` là tên ngắn |
| `day28_agent_tool_calls_total{tool,outcome}` | agent-api | `tool` là tên ngắn (đã qua kiểm quyền); `outcome` ∈ `ok`, `error` |
| `day28_pipeline_steps_total{step,outcome}` | pipeline | `step` ∈ bronze, silver, contract, gold, publish, docs_*; `outcome` ∈ `ok`, `error` |
| `day28_pipeline_gold_version` | pipeline | gauge, phiên bản Gold đã công bố |
| `day28_pipeline_published_seconds` | pipeline | gauge, unix time lần publish gần nhất |
| `day28_pipeline_cdc_delay_seconds` | pipeline | gauge |
| `day28_sandbox_runs_total{outcome}` | sandbox-runner | `ok`, `error`, `timeout`, `oom` |
| `day28_a2a_tasks_total{outcome}` | research-agent | `completed`, `failed` |
| metrics gốc | litellm (`/metrics/`, có dấu `/`), qdrant, prometheus | |

Quy ước để SLO không báo sai:

- Một lượt chat chờ duyệt người (`approval_required`) **tính là thành công** khi đo availability: availability = (`ok` + `approval_required`) / tổng.
- Bước `bronze` mà không có sự kiện mới (`changed=false`) vẫn **tính `outcome="ok"`**: đó là nhịp tim của Airflow cho `PipelineStalled`. Vi phạm contract tính `outcome="error"` cho bước `contract`.
- Nhãn `tool` và `role` chỉ nhận giá trị trong tập đã biết (tránh bùng nổ cardinality).
- **Khởi tạo sẵn mọi tổ hợp nhãn đã biết bằng 0 lúc service khởi động**, ví dụ `CHATS.labels(outcome=o)` cho mỗi `o` trong `ok, approval_required, error`, và mỗi cặp `step` × `outcome` của pipeline. Lý do: `increase()` không thấy bước nhảy từ "chưa có series" lên 1, nên lỗi đầu tiên sau khi khởi động sẽ bị đếm thiếu. Riêng alert `PipelineErrors` đã có vế dự phòng cho trường hợp này, các chỉ số khác thì chưa.
- Mỗi service Python tự build mở `GET /metrics` và `GET /health` không cần token.

## 6. Định nghĩa dữ liệu dùng chung

Với mỗi khách hàng, `confirmed_total_vnd` là tổng `amount_vnd` của các đơn trong `erp.orders` có `status IN ('confirmed','paid')`. Đơn `draft` không được tính. Nếu không có đơn nào thỏa điều kiện, tổng bằng `0`.

Gold, `serving.account_features`, `query_gold` và câu trả lời của agent phải dùng cùng định nghĩa này. Bộ `make test` đối chiếu kết quả với truy vấn SQL trực tiếp trên `erp.orders`, nguồn của Silver (Silver nằm trong MinIO, bộ test chỉ dùng thư viện chuẩn), nên Gold phải được công bố lại sau mỗi lần dữ liệu nguồn đổi.

## 7. Quy ước chung

- Không hardcode ID khách hàng, số tiền, phiên bản Gold hay kết quả test trong code (trừ 20 điểm): đọc từ dữ liệu hiện có.
- Mọi thao tác ghi có `idempotency_key`; viewer không bao giờ ghi được.
- Tên model alias trong LiteLLM: `llm` (chat) và `embed` (embedding 384 chiều, `mode: embedding`).
- Mỗi checkpoint lưu đầu ra thật vào `evidence/cpN-*.txt`.
