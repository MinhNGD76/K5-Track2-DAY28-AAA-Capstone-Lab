# Pipeline Data · #12 và #13

Từ thư mục gốc, chạy `python pipeline/tests/run.py` với Docker Compose hỗ trợ `--wait` và `!reset`. Test dùng các file Compose gốc, Core và Data trong project riêng với mật khẩu ngẫu nhiên. `tests/ports.yaml` bỏ cổng host của MinIO và pipeline, còn Kafka Connect dùng cổng ngẫu nhiên. Cuối test, script dọn container và volume của project đó.

## Kiểm tra tích hợp MCP Data và MCP Actions (#16, #17)

Chạy `python pipeline/tests/run.py --mcp` từ gốc repo. Lệnh này thêm `mcp-data` và `mcp-actions` vào project thử nghiệm, dùng JWT tạm và gọi trực tiếp MCP qua HTTP trong container. Không cần `.llm.env`, LiteLLM hay Agent. Cổng MCP trên máy chủ được bỏ trong `tests/mcp.yaml`.

Sau lần publish đầu, bộ test chạy `selftest.py` của Gateway cho 5 công cụ và quyền truy cập. Mỗi lần thêm, sửa, kiểm tra dữ liệu vượt trần, phục hồi hoặc xóa khách, test đối chiếu `query_gold` với API pipeline cho từng khách thử nghiệm, danh sách khách và tổng hợp vùng. Phiên bản từ `get_lineage` phải khớp `/publication`. Khi dữ liệu vượt trần, CRM đã thay đổi nhưng Gold phải giữ dữ liệu hợp lệ trước đó.

Sau khi xóa khách thử nghiệm, `mcp-actions/selftest.py` gửi yêu cầu cho một khách có sẵn với hai khóa chống trùng. Test lấy hai mã yêu cầu mới từ Postgres, kiểm tra chúng trong Silver rồi đối chiếu `read_erp` và `query_gold`. Số yêu cầu đang mở của khách phải tăng đúng hai sau publish, còn doanh thu xác nhận phải giữ nguyên. Các lần ghi chỉ tác động đến DB tạm.

## Ghép với #3, #5 và #9

- Build context `./pipeline`, profile `data`, mạng `core-net` và `agents-net`, giới hạn RAM 2 GiB, bind `127.0.0.1:28116:28116`.
- Cấp riêng `PIPELINE_TOKEN`, `INGEST_DB_PASSWORD`, `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`. Mặc định dùng `http://minio:9000` và `kafka:9092`. Nếu cần, đổi bằng `MINIO_ENDPOINT` và `KAFKA_BOOTSTRAP_SERVERS`.
- #5 phải tạo bucket `lake`. Đợi #9 tạo ba topic, mỗi topic đúng một partition. Giữ một replica và một worker ghi Delta. Khóa trong tiến trình tuần tự hóa các lệnh ghi, không đồng bộ giữa nhiều container.
- `GET /health` kiểm tra tiến trình. `GET /metrics` cho Prometheus. Cả hai công khai.
- Dùng Bearer token cho `POST /steps/bronze`, sau đó `POST /steps/silver`. Cả hai nhận JSON `{"airflow_run_id":"..."}`, trả `changed` và `rows`. Bronze trả thêm `quarantined`. Khi Bronze không có sự kiện hợp lệ mới, DAG có thể dừng sớm. Nếu Silver lỗi sau khi Bronze đã ghi, retry trực tiếp Silver.

## Dữ liệu trong bucket lake

- `bronze/cdc` lưu sự kiện hợp lệ theo topic và offset, append tối đa 10.000 bản ghi mỗi lượt. Khi Kafka mất offset do retention hoặc reset, bước trả lỗi để tránh âm thầm bỏ sót dữ liệu.
- `quarantine/cdc/<topic>/<offset>.json` giữ key và value lỗi dạng Base64. `checkpoints/skipped.json` ghi offset đã bỏ qua của tombstone hoặc sự kiện lỗi sau khi append thành công. Offset hợp lệ lấy từ Delta.
- `silver/accounts`, `silver/orders`, `silver/credit_requests` được dựng lại bằng DuckDB từ lịch sử Bronze. Số tiền dùng BIGINT, thời gian dùng TIMESTAMPTZ. Dòng mới nhất có op=d bị loại. Bảng không đổi được giữ nguyên phiên bản.
- `lineage/YYYYMMDD/` lưu cặp sự kiện OpenLineage theo run ID. Nhóm Gateway có thể thêm router riêng cho `docs_*` ở #15 mà không cần sửa module Bronze và Silver.

## Từ Silver đến Gold

Gọi tuần tự các bước sau với cùng định dạng xác thực và body như Bronze. Mỗi bước kiểm tra phiên bản đầu vào trước khi ghi. Dùng một worker như hướng dẫn ở trên.

1. `POST /steps/contract` chạy 20 phép kiểm SQL trong `contracts/silver.yaml`. Mỗi lần chạy lưu báo cáo ở `contracts/<uuid>.json` trên MinIO. Nếu có vi phạm, API trả 422 với `detail.failed`, lưu dòng lỗi và phiên bản Silver ở `quarantine/contract/`. Airflow dừng lượt này và không retry 422.
2. `POST /steps/gold` chỉ nhận đúng bộ phiên bản Silver đã đạt contract. DuckDB tính riêng số đơn và số yêu cầu trước khi ghép với khách hàng. `confirmed_count` và `confirmed_total_vnd` tính cả `confirmed` và `paid`. `open_requests` chỉ đếm `submitted`. Ghi hai bảng Delta, lưu cặp phiên bản ở `checkpoints/gold.json`.
3. `POST /steps/publish` dùng vai trò `ingest` để upsert và loại khách đã xóa trong một transaction Postgres. Sau commit mới ghi `manifests/latest.json`. Nếu ghi manifest lỗi sau commit, serving có thể đi trước API. Chạy lại publish với cùng đầu vào để đồng bộ. Không có transaction chung giữa Postgres và MinIO.

## API đọc cho #16

Tất cả các đường dẫn dưới đây cần Bearer token. Các API dữ liệu trả 404 khi chưa công bố hoặc không tìm thấy khách.

| GET | Kết quả |
|---|---|
| `/publication` | Manifest có `gold_version`, `region_version`, `published_at` UTC, `cdc_delay` (giây), phiên bản Silver và số dòng |
| `/facts/{account_id}` | Một object gồm `account_id`, `region`, `credit_vnd`, `confirmed_count`, `confirmed_total_vnd`, `open_requests`, `gold_version` |
| `/gold/account_facts?offset=0&limit=100` | `gold_version`, tổng số khách `total` và mảng `rows` xếp theo `account_id` tăng dần |
| `/gold/region_summary` | Object gồm `gold_version` và mảng `rows` tổng hợp theo vùng |
| `/tables` | Map đường dẫn Delta sang `version` và `rows` vật lý mới nhất, có thể gồm Gold đang chờ publish |
| `/lineage/events?limit=20` | Mảng sự kiện mới nhất trước, giới hạn từ 1 đến 100 |

Khi `query_gold` chọn `account_facts` và bỏ trống `account_id`, đọc từ `offset=0` với `limit` từ 1 đến 500 (mặc định 100). Ở trang sau, tăng `offset` theo số dòng đã đọc và truyền thêm `gold_version` của trang đầu. Nếu nhận HTTP 409, bỏ các trang đã lấy và đọc lại từ đầu để tránh trộn hai phiên bản công bố.

## Phối hợp với #15

Compose cấp file của #10 tại `/app/data/documents/policies.json` trong pipeline ở chế độ chỉ đọc. Sau khi tạo view DuckDB `documents` có năm cột `id, title, category, min_role, content`, gọi `quality.evaluate(db, "documents")` để lấy số vi phạm của 7 quy tắc, gồm định dạng mã và đối chiếu nhóm trong mã với `category`. Các bước `docs_*` thuộc #15, trong đó `docs_contract` xử lý kết quả trước khi embed.

Trong cùng một file nguồn, mỗi mã tài liệu chỉ được xuất hiện một lần. Nếu trùng mã, `docs_bronze` trả HTTP 422 với `documents_unique`, lưu báo cáo trong `contracts/` và `quarantine/contract/` trước khi ghi Delta. Sửa file nguồn rồi chạy lại DAG. Một mã đã xuất hiện ở lượt trước vẫn có thể được cập nhật bình thường.

Chạy riêng test với 48 tài liệu và bản sao có lỗi bằng Bash tại gốc repo.

```bash
docker build -t day28-pipeline ./pipeline
docker run --rm -i --network none -v "$PWD/pipeline/tests:/checks:ro" -e PYTHONPATH=/app day28-pipeline python /checks/contracts_test.py < data/documents/policies.json
```
