# Pipeline Data · #12

Từ thư mục gốc, chạy `python pipeline/tests/run.py` với Docker Compose v2 hỗ trợ `--wait`. Test dùng project riêng, mật khẩu ngẫu nhiên và MinIO tạm. Cuối test, script dọn container và volume của project đó. File `tests/stack.yaml` chỉ dùng cùng hạ tầng thử nghiệm của #9.

## Ghép với #3, #5 và #9

- Build context `./pipeline`, profile `data`, mạng `core-net` và `agents-net`, giới hạn RAM 2 GiB, bind `127.0.0.1:28116:28116`.
- Cấp riêng `PIPELINE_TOKEN`, `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`. Mặc định dùng `http://minio:9000` và `kafka:9092`. Nếu cần, đổi bằng `MINIO_ENDPOINT` và `KAFKA_BOOTSTRAP_SERVERS`.
- #5 phải tạo bucket `lake`. Đợi #9 tạo ba topic, mỗi topic đúng một partition. Giữ một replica và một worker ghi Delta. Khóa trong tiến trình tuần tự hóa các lệnh ghi, không đồng bộ giữa nhiều container.
- `GET /health` kiểm tra tiến trình. `GET /metrics` cho Prometheus. Cả hai công khai.
- Dùng Bearer token cho `POST /steps/bronze`, sau đó `POST /steps/silver`. Cả hai nhận JSON `{"airflow_run_id":"..."}`, trả `changed` và `rows`. Bronze trả thêm `quarantined`. Khi Bronze không có sự kiện hợp lệ mới, DAG có thể dừng sớm. Nếu Silver lỗi sau khi Bronze đã ghi, retry trực tiếp Silver.

## Dữ liệu trong bucket lake

- `bronze/cdc` lưu sự kiện hợp lệ theo topic và offset, append tối đa 10.000 bản ghi mỗi lượt. Khi Kafka mất offset do retention hoặc reset, bước trả lỗi để tránh âm thầm bỏ sót dữ liệu.
- `quarantine/cdc/<topic>/<offset>.json` giữ key và value lỗi dạng Base64. `checkpoints/skipped.json` ghi offset đã bỏ qua của tombstone hoặc sự kiện lỗi sau khi append thành công. Offset hợp lệ lấy từ Delta.
- `silver/accounts`, `silver/orders`, `silver/credit_requests` được dựng lại bằng DuckDB từ lịch sử Bronze. Số tiền dùng BIGINT, thời gian dùng TIMESTAMPTZ. Dòng mới nhất có op=d bị loại. Bảng không đổi được giữ nguyên phiên bản.
- `lineage/YYYYMMDD/` lưu cặp sự kiện OpenLineage theo run ID. Kiểm tra dữ liệu nghiệp vụ, Gold và publish thuộc #13. Nhóm Gateway có thể thêm router riêng cho `docs_*` ở #15 mà không cần sửa module Bronze và Silver.
