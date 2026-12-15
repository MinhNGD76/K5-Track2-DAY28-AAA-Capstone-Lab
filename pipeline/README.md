# Pipeline Data · #12 và #13

Từ thư mục gốc, chạy `python pipeline/tests/run.py` với Docker Compose v2 hỗ trợ `--wait`. Test dùng project riêng, mật khẩu ngẫu nhiên và MinIO tạm. Cuối test, script dọn container và volume của project đó. File `tests/stack.yaml` chỉ dùng cùng hạ tầng thử nghiệm của #9.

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
| `/gold/region_summary` | Object gồm `gold_version` và mảng `rows` tổng hợp theo vùng |
| `/tables` | Map đường dẫn Delta sang `version` và `rows` vật lý mới nhất, có thể gồm Gold đang chờ publish |
| `/lineage/events?limit=20` | Mảng sự kiện mới nhất trước, giới hạn từ 1 đến 100 |

## Phối hợp với #15

Contract tài liệu chạy riêng theo lịch tài liệu. Sau khi tạo view DuckDB `documents` có năm cột `id, title, category, min_role, content`, gọi `quality.evaluate(db, "documents")` để lấy số vi phạm theo từng quy tắc. Bước `docs_contract` của #15 chịu trách nhiệm xử lý kết quả trước khi embed. Thử kiểm tra cả dữ liệu hợp lệ và bản sao cố tình làm hỏng khi có file từ #10 (Bash, tại gốc repo):

```bash
docker build -t day28-pipeline ./pipeline
docker run --rm -i --network none -v "$PWD/pipeline/tests:/checks:ro" -e PYTHONPATH=/app day28-pipeline python /checks/contracts_test.py < data/documents/policies.json
```
