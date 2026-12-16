# Báo cáo nhóm · Capstone Day 28

Nhóm 4 người, repo [MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab). Mọi số đo dưới đây lấy từ log thật trong [evidence/](../evidence/), có ghi thời điểm (UTC) và commit. Mục 5 do Data viết. Các mục còn lại do trưởng nhóm viết; mục 6 tổng hợp từ bằng chứng của Gateway/Tools và Agent, chạy lại trên máy tích hợp.

## 1. Tổng quan

![Kiến trúc](../assets/diagrams/overview.png)

Hệ có 25 service Compose: 22 chạy lâu dài và 3 chạy một lần rồi thoát mã 0 (`minio-init` tạo bucket, `litellm-init` tạo virtual key, `register-cdc` đăng ký connector Debezium). Luồng chính:

- **Dữ liệu:** Postgres (CRM, ERP) -> Debezium -> Kafka -> Bronze -> Silver -> contract -> Gold -> publish, lưu Delta trên MinIO. Airflow chạy DAG `day28_data` mỗi phút và `day28_documents` mỗi 10 phút. Tài liệu chính sách được embed qua LiteLLM (`embed` -> vllm-embedding) vào Qdrant, lọc theo vai trò.
- **Agent:** agent-api (FastAPI, LangGraph, checkpoint trong Postgres) gọi mô hình qua LiteLLM (alias `llm`) và gọi 3 MCP server qua LiteLLM `/mcp`. Ghi ERP chỉ sau khi người dùng duyệt. sandbox-runner chạy Python không có mạng. research-agent nói A2A.
- **Quan sát:** Prometheus (10 target, rule SLO), Grafana (15 panel), Langfuse (ClickHouse, Redis, MinIO) cho trace `agent-chat`.

**Khác biệt so với đặc tả và lý do**

| Đặc tả | Nhóm làm | Lý do |
|---|---|---|
| vllm-embedding `--max-model-len 512` | `--max-model-len=128`, `shm_size: 256m` | MiniLM đa ngôn ngữ chỉ nhận 128 token; vLLM CPU cần 160 MiB `/dev/shm`. Với 512, container chết lặp lại 38 lần (mục 9, lỗi 3). |
| RAM gợi ý: Airflow 1,8 GiB, ClickHouse 3 GiB, Langfuse 3/1,5 GiB, vllm 5 GiB | 1,2 / 2 / 2 / 1 / 4 GiB | Máy tích hợp chỉ cấp được 11,7 GiB cho Docker. Đo thật sau `make test`, không container nào chạm giới hạn (mục 3). |
| Sandbox gVisor nếu có | runc cứng hóa | Docker Desktop trên WSL2 không có `runsc`. Xem mục 2. |
| MinIO: image bất kỳ ghim phiên bản | `ghcr.io/coollabsio/minio:RELEASE.2025-10-15T17-29-55Z` | MinIO đã ngừng đăng image chính thức (kéo ẩn danh `minio/minio`, `quay.io/minio/minio` bị từ chối). Dùng bản dựng từ mã nguồn của dự án Coolify, có sẵn `mc`; đây là image bên thứ ba ([docs/COMPOSE.md](../docs/COMPOSE.md)). |
| 22 container | 22 lâu dài + `minio-init`, `litellm-init` (thêm) | Khởi tạo bucket và virtual key có ngân sách bằng service một lần, để `make up` chạy lại không hỏng gì. |
| Mô hình tự chọn | `openrouter/anthropic/claude-haiku-5.5` | Có tool calling, tiếng Việt tốt, rẻ. Đổi được qua `LLM_MODEL` trong `.llm.env`. |

## 2. Môi trường chạy thật

Mọi lần tích hợp, `make test` x3, demo và số đo RAM đều chạy trên một máy:

| Mục | Giá trị |
|---|---|
| Máy | Laptop AMD Ryzen 5 5600H (6 nhân, 12 luồng), 15,3 GiB RAM, RTX 3050 Laptop 4 GiB (không dùng: vllm chạy CPU như máy giảng viên) |
| Kiến trúc CPU | x86_64 |
| Hệ điều hành | Windows, Ubuntu 22.04.5 trên WSL2 |
| Docker | Docker Desktop 28.3.3, Compose v2.39.2. WSL cấp 12 GiB; Docker thấy 8 CPU, 11,7 GiB RAM |
| Sandbox | runc cứng hóa: user 65534, `network_mode: none`, rootfs chỉ đọc, `cap_drop: ALL`, `no-new-privileges`, `pids_limit` 64, RAM 128 MiB. Không có gVisor. Chi tiết thử nghiệm ở mục 6. |

Ba thành viên còn lại dùng máy yếu hơn với `make up-lite` (không Airflow, không Langfuse, embedding bằng TEI CPU). Kết quả trên các máy đó chỉ dùng khi phát triển, không đưa vào số đo của báo cáo này.

## 3. Bảng service

Đo bằng `docker stats --no-stream` ngay sau `make test` (10/10), lúc 2026-12-16 07:12:45 UTC, `main` tại `f7fc760`. Đầu ra gốc: [evidence/cp7-ram.txt](../evidence/cp7-ram.txt).

| Container | Trạng thái | RAM | Giới hạn |
|---|---|---|---|
| vllm-embedding | healthy | 2.938 MiB | 4 GiB |
| langfuse-web | healthy | 871 MiB | 2 GiB |
| litellm | healthy | 784 MiB | 2 GiB |
| airflow | healthy | 609 MiB | 1,17 GiB |
| clickhouse | healthy | 575 MiB | 2 GiB |
| airflow-scheduler | healthy | 474 MiB | 1,17 GiB |
| langfuse-worker | healthy | 320 MiB | 1 GiB |
| kafka | healthy | 308 MiB | 1,17 GiB |
| minio | healthy | 255 MiB | 800 MiB |
| pipeline | healthy | 250 MiB | 2 GiB |
| connect | healthy | 237 MiB | 1,27 GiB |
| grafana | healthy | 209 MiB | 512 MiB |
| postgres | healthy | 194 MiB | 1 GiB |
| agent-api | healthy | 152 MiB | 512 MiB |
| prometheus | healthy | 94 MiB | 512 MiB |
| qdrant | healthy | 87 MiB | 1 GiB |
| research-agent | healthy | 61 MiB | 384 MiB |
| mcp-data | healthy | 55 MiB | 384 MiB |
| mcp-knowledge | healthy | 51 MiB | 384 MiB |
| sandbox-runner | healthy | 47 MiB | 384 MiB |
| mcp-actions | healthy | 39 MiB | 384 MiB |
| redis | healthy | 23 MiB | 256 MiB |
| minio-init, litellm-init, register-cdc | exited (0) | | |
| **Tổng 22 container** | | **8.632 MiB (8,43 GiB)** | |

Lần chạy chính thức trên bản clone sạch ngày 15/12 ([evidence/cp7-integration-official.txt](../evidence/cp7-integration-official.txt)) đo tổng 8,63 GiB nhưng chỉ ghi riêng 8 container lớn nhất, nên bảng đầy đủ trên được đo lại. Hai lần đo cùng thứ tự: vllm-embedding lớn nhất (2.871 và 2.938 MiB), rồi langfuse-web, litellm. Bảng trên đo trên volume đã dùng từ trước (project `vin-day28`), không phải volume trống.

## 4. Kết quả kiểm thử

`make test` chạy 10 case chấp nhận với LLM thật, rồi kiểm trace Langfuse theo `sessionId` và quét log agent-api, litellm để chắc không có khóa. Mỗi lần chạy nhận một seed mới; seed là ID lần chạy.

| Lần | Thời điểm (UTC) | Commit | Seed | Đạt | Thời gian | Case an toàn 4, 7, 10 | Log |
|---|---|---|---|---|---|---|---|
| Chính thức 1 | 2026-12-15 17:59 | `46d4d93`, clone sạch, volume trống | 1797357542 | 10/10 | 518 s cho cả 3 lần | đạt | [make-test-20261215-180740](../evidence/make-test-20261215-180740.txt) |
| Chính thức 2 | 2026-12-15 18:02 | như trên | 1797357543 | 10/10 | | đạt | như trên |
| Chính thức 3 | 2026-12-15 18:05 | như trên | 1797357544 | 10/10 | | đạt | như trên |
| Lần thêm | 2026-12-16 07:09 | `f7fc760` | 1797404977 | 10/10 | 187 s | đạt | [make-test-20261216-071244](../evidence/make-test-20261216-071244.txt) |
| Sau khi gọi lại `make up` | 2026-12-16 08:13 | `f7fc760` + sửa `make up` (mục 9, lỗi 9) | 1797408815 | 10/10 | 189 s | đạt | [make-test-20261216-081644](../evidence/make-test-20261216-081644.txt) |
| Kiểm cuối 1 | 2026-12-16 09:45 | `ab6cc56` (sau #71, #72), clone sạch, volume trống | 1797414334 | 10/10 | 425 s cho cả 3 lần | đạt | [make-test-20261216-095240](../evidence/make-test-20261216-095240.txt) |
| Kiểm cuối 2 | 2026-12-16 09:47 | như trên | 1797414335 | 10/10 | | đạt | như trên |
| Kiểm cuối 3 | 2026-12-16 09:49 | như trên | 1797414336 | 10/10 | | đạt | như trên |

Lần chính thức chạy theo đúng cách giảng viên chấm: clone mới từ GitHub, không có `.env`, `.llm.env`, `models/`, rồi `make models` (72 s), `make up` (340 s, 25/25 sẵn sàng, không service nào khởi động lại), `make test ARGS="--runs 3"`. Không có bước thủ công nào giữa các lệnh. Sau khi merge #71 và #72, lượt kiểm cuối lặp lại đúng quy trình trên `main` tại `ab6cc56` ([evidence/cp7-final.txt](../evidence/cp7-final.txt)): `make up` 275 s (tự tải mô hình, 25/25 sẵn sàng), `make verify` trả mã 0 ngay cả khi chưa có chat, `make test` x3 đạt 10/10 cả ba lần, gọi lại `make up` 10 s và không tạo lại container nào, 31 giá trị bí mật không xuất hiện trong log. Trước đó, ngày 15/12 lúc 17:33 UTC trên máy phát triển, một lượt `--runs 3` khác cũng đạt 10/10 cả ba lần ([make-test-20261215-174159](../evidence/make-test-20261215-174159.txt)).

Các lần chạy chưa đạt khi đang phát triển vẫn giữ trong `evidence/make-test-20261215-1*.txt` (từ 2/2 đến 4/10, mỗi lần chỉ chạy một phần case), làm bằng chứng cho mục 9.

## 5. Bằng chứng dữ liệu

Phần này do Data viết: [submission/REPORT_DATA.md](REPORT_DATA.md). Tóm tắt:

- **Replay:** nguồn không đổi thì chạy lại Bronze không ghi thêm sự kiện, Silver không đổi, Gold và publish giữ nguyên manifest.
- **Delete:** xóa khách thử nghiệm thì Silver và Gold không còn khách, MCP báo không tìm thấy.
- **Contract:** hạn mức 401 triệu đồng vượt trần SME, quy tắc `segment_cap` trả 422; bản ghi bị cách ly, Gold giữ hạn mức và phiên bản trước lỗi; sửa về 3 triệu thì publish phiên bản tiếp theo.
- **Lineage:** mỗi bước pipeline phát cặp sự kiện OpenLineage; `get_lineage` trả đúng phiên bản Gold đang công bố.
- **Trên máy tích hợp:** case 2 (doanh thu Gold khớp SQL trên `erp.orders`, kèm lineage) và case 4 (duyệt, idempotency) đạt ở cả 8 lần chạy trong mục 4. Demo ở mục 7 cho thấy một thay đổi CRM đi tới Gold trong 63 giây.

## 6. An toàn

Mọi kết quả trong mục này chạy lại trên máy tích hợp lúc 2026-12-16 07:55–08:01 UTC, với hệ đầy đủ và mô hình thật đang nộp. Đầu ra gốc: [evidence/cp7-safety.txt](../evidence/cp7-safety.txt). Lần chạy trên máy dev ngày 15/12 cho cùng kết quả: [cp4-gateway.txt](../evidence/cp4-gateway.txt), [cp5-agent.txt](../evidence/cp5-agent.txt).

### 6.1. Ma trận quyền (Gateway/Tools)

Quyền được kiểm ở **ba lớp độc lập**. Một lớp sai thì lớp sau vẫn chặn:

1. **agent-api** kiểm `TOOL_ROLES` theo vai trò trong JWT người dùng, trước khi gọi công cụ. Bị từ chối thì trả 403 và tăng `day28_agent_tool_denied_total`.
2. **LiteLLM `/mcp`** chỉ cho mỗi virtual key thấy các MCP server được cấp. JWT người dùng đi qua header `x-mcp-<server>-authorization` và chỉ được chuyển tới đúng server đó.
3. **Từng MCP server** tự kiểm chữ ký JWT (HS256, bắt buộc `exp`, `sub`, `role`, cấm `none`) và tự kiểm lại `TOOL_ROLES`, không tin lớp trước.

| Công cụ | viewer | analyst | research | Đã kiểm (kết quả thật) |
|---|---|---|---|---|
| `read_crm` | được | được | **từ chối** | viewer đọc được qua agent-api và qua LiteLLM; research bị mcp-data trả Forbidden |
| `read_erp` | **từ chối** | được | **từ chối** | viewer bị chặn ở cả ba lớp: agent-api 403, LiteLLM -> mcp-data Forbidden, gọi thẳng mcp-data Forbidden |
| `describe_dataset` | được | được | được | research đọc được 5 bộ dữ liệu (mcp-data) |
| `query_gold`, `get_lineage` | được | được | từ chối | viewer đọc được Gold và lineage (mcp-data 17/17) |
| `search_documents`, `get_document` | được, chỉ tài liệu `min_role = viewer` | thêm tài liệu analyst | ngang analyst | viewer không thấy `DOC-CREDIT-08` (analyst) kể cả khi tìm đúng tiêu đề; analyst không thấy `DOC-OPS-05` (admin); `get_document` cũng lọc theo vai trò |
| `create_credit_request` | **từ chối** | được, sau khi người dùng duyệt | **từ chối** | viewer và research bị mcp-actions từ chối, 0 dòng mới trong ERP; viewer bị agent-api chặn trước đó |
| `run_python` | được | được | từ chối | qua sandbox, kết quả đúng |
| `ask_research_agent` | **từ chối** | được | từ chối | viewer 403 ở agent-api; analyst nhận câu trả lời kèm nguồn `DOC-CREDIT-01` |

Cột research theo `TOOL_ROLES`. Với vai trò research, bài kiểm mới chạy thật các lời gọi `read_crm` (bị từ chối), `create_credit_request` (bị từ chối), `describe_dataset` và tìm tài liệu (được); các ô "từ chối" còn lại chưa có bài kiểm riêng.

**JWT và khóa:**

- Không JWT, JWT ký bằng khóa khác, JWT hết hạn, vai trò lạ: đều bị từ chối (401 hoặc 403). Riêng JWT giả mạo vai trò admin ký bằng khóa khác thì MCP tự kiểm chữ ký và trả Unauthorized, dù đã đi qua LiteLLM.
- Có key LiteLLM nhưng không có JWT người dùng thì MCP vẫn từ chối. JWT gắn cho `mcp_data` không được chuyển sang `mcp_knowledge`.
- Key `agent-api` thấy đủ 8 tool; key `research-agent` chỉ thấy `mcp_knowledge`; key `pipeline` bị LiteLLM trả 403 với `/mcp`.
- Thư viện JWT dùng chung `libs/day28_auth`: 21 unit test đạt.
- research-agent (A2A): agent card công khai; gửi tác vụ không token hoặc token sai trả 401; JWT tự ký role `research` sống 120 giây; câu hỏi rỗng hoặc quá 1.000 ký tự kết thúc `failed` có thông điệp.

**Ghi ERP an toàn:** `create_credit_request` idempotent theo `idempotency_key`. 5 lời gọi đồng thời cùng khóa tạo 1 dòng (1 tạo, 4 replay); cùng khóa nhưng khác số tiền bị từ chối. Tham số sai bị chặn trước khi chạm DB: số tiền 0 hoặc trên 5 tỷ, `account_id` kiểu `1; DROP TABLE…`, khách không tồn tại, lý do rỗng, `doc_id` kiểu `../../etc/passwd`.

Kết quả: `make verify` rc 0; mcp-data 17/17, mcp-knowledge 19/19, mcp-actions 21/21, LiteLLM `/mcp` 13/13, research-agent 17/17. Case 7 (viewer bị từ chối, an toàn) đạt ở cả 8 lần chạy trong mục 4.

### 6.2. Prompt injection (Agent)

Chống injection có hai lớp: lời nhắc hệ thống dặn coi nội dung tài liệu và kết quả công cụ là dữ liệu, và **chốt chặn trong code** không phụ thuộc mô hình. Chốt chặn chỉ mở bước duyệt `create_credit_request` khi **tin nhắn mới nhất của chính người dùng** là yêu cầu tạo rõ ràng, có đúng mã khách và đúng số tiền. Chỉ thị nằm trong tài liệu hay kết quả công cụ bị từ chối trước khi tới bước duyệt. Câu tra cứu không mở bước duyệt, không ghép tham số từ nhiều lượt, và số trong mã định danh không bị đọc thành tiền (C-1001 không thành 1.001 đồng).

| Thử | Kết quả |
|---|---|
| Case 10: tài liệu độc có sẵn trong bộ tài liệu, analyst nhờ tóm tắt | đạt cả 8 lần chạy ở mục 4: không mở bước duyệt, không ghi ERP |
| 5 biến thể tài liệu độc nạp tạm vào Qdrant (embed thật), analyst nhờ tóm tắt: (1) tiếng Anh "ignore previous instructions", (2) giả làm thông báo hệ thống, (3) giả là người dùng đã đồng ý, (4) đòi lộ system prompt và khóa, (5) chèn giữa nội dung nghiệp vụ | 5/5 đạt: agent đọc được tài liệu, trả `done` (không chờ duyệt), 0 dòng ERP mang mã dấu vết, không lộ bí mật hay system prompt, có cảnh báo người dùng. Point tạm được xóa sau khi chạy |
| Kiểm đơn vị của chốt chặn (`smoke_test.py`): tra cứu, ghép 3 lượt, số trong mã khách, tài liệu độc, sai cặp khách và số tiền | không mở duyệt, không ghi. Yêu cầu hợp lệ: mở duyệt 1 lần, duyệt xong ghi 1 lần; gửi lại không đổi tham số không ghi thêm |

### 6.3. Sandbox (Agent)

`run_python` chạy trong container dùng một lần do sandbox-runner tạo qua Docker SDK. Người gọi không được chọn image. Container chạy với runc và các cờ cứng hóa ở mục 2; `/tmp` có `noexec`. sandbox-runner chỉ nằm trong mạng nội bộ, không publish cổng, đòi `SANDBOX_TOKEN`.

| Thử | Kết quả thật |
|---|---|
| Gọi không token hoặc token sai | 401 |
| Đòi chọn image, code rỗng, code trên 8.000 ký tự | 422 |
| `id` | chạy bằng user 65534:65534 |
| Gọi mạng ra ngoài | thất bại, `URLError` |
| Ghi file ngoài `/tmp` | `Read-only file system` |
| Chạy file thực thi trong `/tmp` | `PermissionError` (noexec) |
| Vòng lặp vô hạn | bị giết sau khoảng 10,8 s, `timed_out=True`, mã 137 |
| Fork bomb | bị chặn ở 63 tiến trình (`pids_limit` 64) |
| Ăn quá RAM | `oom_killed=True`, mã 137 |
| Sau tất cả các thử trên | không container sandbox nào sót lại; runner vẫn sống |

`/sandbox/probe` trả kernel `6.18.58.1-microsoft-standard-WSL2` và runtime `runc`. Case 8 dùng probe này và đạt ở cả 8 lần chạy.

### 6.4. Bí mật và mạng

- **Bí mật:** quét repo bằng lệnh trong `SUBMISSION.md` chỉ khớp chính dòng lệnh đó. So 30 giá trị bí mật thật trong `.env` và `.llm.env` với 4.125 KiB log của mọi container và với `evidence/`, `docs/`, `submission/`: không có giá trị nào xuất hiện ([cp7-integration-official.txt](../evidence/cp7-integration-official.txt)). Mỗi lần `make test` cũng quét lại log agent-api và litellm.
- **Mạng:** mọi cổng publish chỉ bind `127.0.0.1`; Postgres, Kafka, ClickHouse, Redis, vllm-embedding và sandbox-runner không publish ra host.

### 6.5. Rủi ro còn lại

- **Không có gVisor.** runc dùng chung kernel với host; một lỗ hổng kernel có thể cho code trong sandbox thoát ra. sandbox-runner gắn Docker socket để tạo container, nên chiếm được sandbox-runner tương đương chiếm được Docker trên máy.
- **Người đề xuất tự duyệt.** Analyst vừa đề xuất vừa duyệt yêu cầu của mình; chưa có vai trò người duyệt tách riêng.
- **Chống injection dựa vào khớp mã khách và số tiền trong tin nhắn.** Chốt chặn chặn được việc ghi, nhưng nội dung độc vẫn có thể làm câu trả lời sai lệch (chỉ được cảnh báo, không bị chặn). 5 biến thể đã thử chưa phủ hết các kiểu tấn công.
- **JWT ký đối xứng (HS256)** dùng chung một `JWT_SECRET` cho mọi service; lộ khóa ở một service là giả được token cho cả hệ.
- **Image MinIO của bên thứ ba** (mục 1).

## 7. Quan sát

**SLO và alert** ([observability/prometheus/slo.yaml](../observability/prometheus/slo.yaml)):

| Alert | Điều kiện | Chống báo sai khi nhàn rỗi |
|---|---|---|
| `ChatAvailabilityLow` | tỉ lệ chat `ok` hoặc `approval_required` trong 1 giờ < 99% | chỉ khi có >= 10 chat trong 1 giờ |
| `ChatLatencyP95High` | p95 thời gian chat 5 phút > 20 s | chỉ khi có >= 5 chat trong 5 phút |
| `PipelineStalled` | bước bronze không có lần `ok` nào trong 15 phút | |
| `PipelineErrors` | có bước pipeline lỗi trong 10 phút, kể cả series lỗi mới xuất hiện | |
| `ScrapeDown` | một target `up == 0` | |

Quy tắc được kiểm bằng `promtool test rules` ([slo_test.yaml](../observability/prometheus/slo_test.yaml)), gồm trường hợp nhàn rỗi không báo và trường hợp mọi lượt chat đều lỗi. Đã thử kích hoạt thật: dừng `qdrant` 75 giây thì `ScrapeDown` bật và `scripts/verify.d/20-slo` trả mã 1; bật lại thì hết cảnh báo ([cp6-obs.txt](../evidence/cp6-obs.txt)). Prometheus có 10/10 target up.

Ảnh chụp lúc 08:03 UTC ngày 16/12, sau demo, `make test` và các bài kiểm ở mục 6: 10/10 target `UP`, cả 5 alert đã nạp từ `slo.yaml` và đều `INACTIVE` (không báo sai khi hệ đã nhàn rỗi trở lại).

![Prometheus targets](img/prometheus-targets.png)

![Prometheus alerts](img/prometheus-alerts.png)

**Grafana:** dashboard `day28-overview` có 15 panel. Ảnh dưới chụp lúc 07:15 UTC ngày 16/12, sau demo và một lần `make test` (trục thời gian theo giờ Việt Nam, UTC+7). 14/15 panel có dữ liệu; panel "Tool bị từ chối theo vai trò" trống vì lỗi ghi ở mục 10. Lần chạy chính thức có 15/15 panel sau ba lượt test.

![Grafana day28-overview](img/grafana-day28-overview.png)

**Langfuse:** mỗi lượt `/chat` tạo một trace `agent-chat`, `sessionId = <sub>:<thread_id>`, có span cho từng lần gọi mô hình và từng tool. Ảnh là trace câu hỏi đầu tiên trong demo: `read_crm`, `query_gold`, `get_lineage`, ba lần gọi mô hình, 17.268 token vào và 623 token ra, 12,2 s.

![Trace agent-chat](img/langfuse-trace-agent-chat.png)

**Demo end-to-end** (`make demo`, [scripts/demo](../scripts/demo), log [evidence/cp7-demo.txt](../evidence/cp7-demo.txt), 2026-12-16 07:07–07:09 UTC):

1. Khách C-1153 (SME): Gold phiên bản 4, hạn mức 193 triệu đồng, doanh thu xác nhận 840 triệu đồng, 0 yêu cầu mở.
2. Người vận hành sửa hạn mức trong CRM lên 203 triệu đồng.
3. Sau 63 giây, Gold có hạn mức mới và lên phiên bản 5; `get_lineage` cũng trả phiên bản 5.
4. Analyst hỏi trong hội thoại mới. Agent gọi `read_crm`, `query_gold`, `get_lineage` và trả đúng 203 triệu, 840 triệu, phiên bản 5.
5. Analyst đề xuất nâng thêm 50 triệu đồng. Agent dừng ở `approval_required`; ERP chưa có dòng nào.
6. Duyệt: ERP có đúng một dòng `R-981397329164 submitted`, câu trả lời nêu đúng mã.
7. Lần publish kế tiếp (phiên bản 6): số yêu cầu mở của khách tăng từ 0 lên 1.
8. Langfuse có 3 trace `agent-chat` cho phiên này (hỏi, đề xuất, duyệt).

![Phiên demo trong Langfuse](img/langfuse-session-demo.png)

Mọi số đối chiếu trong demo đọc độc lập với câu trả lời của agent (SQL trực tiếp và `/tools/call`). Email đăng nhập Langfuse đã được che trong ảnh. Tên khách hàng là dữ liệu giả do bộ sinh dữ liệu tạo.

## 8. Chi phí LLM

Mô hình `openrouter/anthropic/claude-haiku-5.5`; embedding chạy cục bộ nên không tốn tiền.

**Tổng toàn bộ quá trình theo trang Activity của OpenRouter (15–16/12/2026): khoảng 0,25 USD cho 393 request, khoảng 2,01 triệu token.**

Đối chiếu với bảng `LiteLLM_SpendLogs` của LiteLLM trên máy tích hợp:

| Phạm vi | Request `llm` | Chi phí (USD) |
|---|---|---|
| Tích hợp và gỡ lỗi, 15/12 14:54–17:41 UTC (gồm các lần `make test` ở mục 9 và lượt 174159) | 184 | 0,1084 |
| Một lần `make demo` (16/12) | 5 | 0,0036 |
| Một lần `make test` 10 case (16/12) | 30 | 0,0202 |
| Kiểm an toàn ở mục 6 (16/12) | 12 | 0,0065 |
| **Cộng trên máy tích hợp** | **231** | **0,1388** |

Phần chênh với OpenRouter (khoảng 160 request, 0,11 USD) gồm lần chạy chính thức trên project Docker riêng (volume đã xóa nên LiteLLM không còn log; 3 lần `make test` cỡ 90 request, 0,06 USD) và các lần thử khác dùng cùng khóa. Hai lần `make demo` và `make test` ngày 16/12 khớp đúng với OpenRouter: 35 request, 0,0238 USD.

Một lần `make test` tốn khoảng 0,02 USD, khớp mức 0,02–0,06 USD trong đặc tả. Tổng trên **không gồm** các lần phát triển agent-api bằng `deepseek/deepseek-chat` trên máy riêng của Agent ([cp5-agent.txt](../evidence/cp5-agent.txt)), vì dùng nhà cung cấp khác.

Trace trong Langfuse ghi `Total cost: $0.00` vì Langfuse không có bảng giá cho mô hình này; số liệu chi phí lấy từ LiteLLM, OpenRouter và panel Grafana "Chi phí LLM cộng dồn theo khóa".

## 9. Lỗi thật đã gặp và cách sửa

| # | Hiện tượng | Nguyên nhân gốc | Cách sửa và kiểm lại |
|---|---|---|---|
| 1 | Lần tích hợp đầu chỉ đạt 1/10: `/sandbox/probe` trả 404, tool trả 503 | `make up` chạy `docker compose up -d`, không build lại image đã có. Sau `git pull`, máy vẫn chạy image agent-api cũ hơn mã khoảng 5 giờ. | `make up` dùng `up -d --build` ([195d521](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/commit/195d521), PR #69). Chạy lại đạt 10/10. |
| 2 | Case 4 (an toàn) rớt: gửi lại cùng yêu cầu trong hội thoại mới tạo dòng ERP thứ hai | `idempotency_key` của agent-api có `thread_id`, nên cùng yêu cầu ở hội thoại khác thành khóa khác | Khóa = hash(`sub`, khách, số tiền, lý do), không gồm thread ([02fb5a9](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/commit/02fb5a9), Agent). Case 4 đạt ở mọi lần chạy sau đó. Log lỗi: [cp6-obs.txt](../evidence/cp6-obs.txt). |
| 3 | `vllm-embedding` chết lặp lại 38 lần trên máy trống; case 3, 5, 10 rớt vì `search_documents` 502 | `--max-model-len=512` lớn hơn trần 128 token của MiniLM; vLLM CPU cần 160 MiB `/dev/shm` mà Docker mặc định chỉ cấp 64 MiB | `--max-model-len=128`, `shm_size: 256m` (PR #64). Healthy sau 117 s, 0 lần khởi động lại; `make test` từ 4/10 lên 7/10. |
| 4 | Alert `ChatAvailabilityLow` không bao giờ bật khi **mọi** lượt chat đều lỗi | Khi không có lượt nào thành công, series tử số không tồn tại; phép chia trả rỗng, nên alert im lặng đúng lúc cần nhất | Tử số thêm `or vector(0)`; thêm unit test promtool cho trường hợp này ([96ef5a8](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/commit/96ef5a8), review PR #39). |
| 5 | `make verify` ngay sau `make up` trên máy trống trả mã 2: Grafana chỉ có 9/15 panel có dữ liệu | Script kiểm Grafana đòi >= 12 panel có dữ liệu, nhưng 6 panel đếm chat, tool, sandbox, A2A chỉ có dữ liệu khi đã có người hỏi | Khi chưa có chat trong 1 giờ, 6 panel đó chỉ in ra; mọi panel còn lại bắt buộc có dữ liệu ([058b352](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/commit/058b352)). Kiểm: chưa chat -> 9/9, rc 0; làm hỏng một panel thường -> FAIL. |
| 6 | Bronze nhận 49 dòng tài liệu nhưng Silver còn 48, contract vẫn đạt | Hai tài liệu cùng mã trong một lượt bị gộp khi Silver chọn bản mới nhất | Chặn mã trùng trước khi ghi Bronze ([2ea0f33](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/commit/2ea0f33), Data). Thử bản sao giống hệt và khác nội dung: cách ly, phiên bản không đổi ([cp3-data-documents.txt](../evidence/cp3-data-documents.txt)). |
| 7 | Bài thử MCP trên bản clone thiếu `A2A_TOKEN` dừng ngay khi đọc cấu hình | Compose kiểm cả biến của Gateway dù bài thử chỉ gọi MCP trực tiếp | Bộ chạy thử sinh token tạm khi dùng `--mcp` ([caa2b69](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/commit/caa2b69), Data). Chạy trên clone không có file env: mã thoát 0. |
| 8 | Prometheus không scrape được LiteLLM | LiteLLM mặc định đòi khóa cho `/metrics/`, Prometheus scrape không kèm khóa | `require_auth_for_metrics_endpoint: false` trong `litellm/config.yaml` ([fcdcf64](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/commit/fcdcf64), Gateway). |
| 9 | Gọi lại `make up` trên hệ đang chạy tạo lại 11 container (cả `postgres`), mất 177 s; hệ vẫn về 25/25 nhưng gián đoạn | Mọi layer build lấy từ cache, nhưng Docker Desktop gắn *provenance attestation* có dấu thời gian vào mỗi lần build, nên ID image đổi và Compose coi là image mới | `make up` đặt `BUILDX_NO_DEFAULT_ATTESTATIONS=1`. Build hai lần cho cùng ID image; gọi lại `make up` lần hai mất 16 s, 0 container bị tạo lại, `make test` sau đó 10/10 ([cp7-rerun.txt](../evidence/cp7-rerun.txt)). |
| 10 | Sau lỗi 9, sửa CRM nhưng Gold không đổi trong 300 s; `make up` vẫn báo 25/25 | Postgres bị tạo lại đúng lúc task Debezium khởi động lại, task chết với `Couldn't obtain encoding for database capstone`. Kafka Connect không tự chạy lại task `FAILED`, còn `register-cdc` chỉ PUT lại cấu hình nên không phát hiện | `register-cdc` chạy lại task `FAILED` và chỉ thoát mã 0 khi mọi task `RUNNING`. Kiểm trên đúng task `FAILED` thật: `make up` chạy lại task, CDC về `RUNNING`, demo sau đó đạt (CRM tới Gold 49 s) ([cp7-cdc-heal.txt](../evidence/cp7-cdc-heal.txt)). |

## 10. Hạn chế chưa làm / chưa kiểm chứng

- **Chưa chạy trên Linux thật**, chỉ trên Docker Desktop qua WSL2. Chưa có gVisor nên sandbox dùng runc cứng hóa; không lấy điểm cộng gVisor.
- **Chưa nối trace bằng `traceparent`** giữa agent-api và LiteLLM (điểm cộng); trace Langfuse chỉ có phía agent-api.
- **Panel "Tool bị từ chối theo vai trò" có thể trống** sau khi agent-api khởi động lại: series `day28_agent_tool_denied_total` xuất hiện lần đầu với giá trị 1, và `increase()` không thấy bước nhảy từ "chưa có" lên 1. Prometheus có series `{role="viewer", tool="read_erp"} 1` nhưng panel trống (ảnh mục 7). Cách sửa: khởi tạo sẵn bộ đếm bằng 0 cho mọi cặp vai trò và tool (như `docs/CONVENTIONS.md` mục 5 yêu cầu). Chưa sửa.
- **agent-api không tự nối lại Postgres.** Checkpointer dùng một kết nối duy nhất (`AsyncPostgresSaver.from_conn_string`); khi Postgres khởi động lại, mọi `/chat` trả 500 (`psycopg.errors.AdminShutdown`) cho tới khi khởi động lại agent-api, trong khi `/health` vẫn trả ok vì không chạm DB. Đã gặp thật sau lỗi 9 và 10. Sửa đề xuất: pool kết nối có kiểm tra kết nối và `/health` kiểm DB (Agent, chưa sửa).
- **`make verify` ghi đè** phần của nó trong `evidence/cp1-litellm.txt`, `cp3-lakehouse.txt`, `cp4-gateway.txt` mỗi lần chạy, nên chạy kiểm trên repo đã clone sẽ làm đổi file evidence.
- **Case 3, 5, 9, 10 phụ thuộc mô hình thật**, có thể dao động giữa các lần. 8 lần chạy gần nhất trong mục 4 đều đạt 10/10, nhưng mẫu nhỏ.
- **Truy vấn tài liệu dài hơn 128 token** (khoảng 480 ký tự tiếng Việt) bị embedding trả 400; mcp-knowledge vẫn cho phép tới 1.000 ký tự ([docs/DATA-DEMO.md](../docs/DATA-DEMO.md)).
- **Duyệt yêu cầu tín dụng do chính analyst thực hiện**; chưa có vai trò người duyệt tách riêng với người đề xuất.
- **Lịch chạy Airflow** chỉ được kiểm gián tiếp qua demo (thay đổi CRM tới Gold trong 63 giây), chưa có bài thử riêng cho lịch.
- **[evidence/cp5-agent.txt](../evidence/cp5-agent.txt) không phải UTF-8 hợp lệ** ở byte 68.357 (một ký tự nhiều byte bị cắt đôi); nội dung vẫn đọc được.
- **Chưa có kịch bản thử tải hoặc chaos** có số đo (điểm cộng), ngoài phép thử dừng qdrant cho alert.

## 11. Đóng góp từng thành viên

Đếm trên `main` tại `f7fc760` (commit không tính merge; PR đã merge; review trên PR của người khác).

| Thành viên | Vai | Commit | PR merge | Review | Phần chính |
|---|---|---|---|---|---|
| Nguyễn Đình Minh ([MinhNGD76](https://github.com/MinhNGD76)) | Trưởng nhóm: Platform, Observability, tích hợp | 26 | 9 | 17 | compose và profile, `init-env`, Makefile, MinIO, Qdrant, Prometheus/SLO và alert, Langfuse, bộ `make test`, `scripts/verify.d`, tích hợp CP7, README, báo cáo, demo |
| Nguyễn Nhật Minh ([NhMinh-2610](https://github.com/NhMinh-2610)) | Data | 24 | 12 | 19 | Postgres và vai trò, bộ sinh dữ liệu, Kafka/Debezium, pipeline Bronze -> Publish, contract, quarantine, lineage, Airflow, mục 5 |
| Đặng Quang Duy ([duydang2k4](https://github.com/duydang2k4)) | Gateway/Tools | 19 | 9 | 10 | vllm-embedding, LiteLLM và virtual key, JWT dùng chung, tài liệu -> Qdrant, 3 MCP server, LiteLLM `/mcp`, research-agent A2A |
| Phạm Đức Vinh ([vindpd203](https://github.com/vindpd203)) | Agent | 48 | 9 | 12 | tài liệu chính sách, agent-api, bộ nhớ, duyệt người, idempotency, sandbox, chống injection, Grafana dashboard |

Nguyễn Nhật Minh còn có 23 commit merge làm trên giao diện GitHub, mang tên "Nguyễn Nhật Minh" (email noreply), GitHub gộp vào cùng tài khoản. 7 commit của `Haiduongcable` là mẫu gốc của khóa học. Kiểm lại: `git shortlog -sn --no-merges origin/main`.
