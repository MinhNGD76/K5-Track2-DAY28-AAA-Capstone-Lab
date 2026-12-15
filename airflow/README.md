# Điều phối dữ liệu · #14

[compose.data.yml](../compose.data.yml) đặt Postgres và Kafka ở profile `core`, Connect, register-cdc và pipeline ở `data`. Hai service Airflow chỉ chạy trong `full`. Webserver dùng cổng `127.0.0.1:28102` và tự migrate DB `airflow`. Scheduler chạy LocalExecutor, chờ webserver, pipeline và đăng ký CDC. Các log task nằm ở volume `airflow-logs`.

## Chạy chung với nhóm

Từ gốc repo, dùng môi trường do #4 sinh theo [.env.example](../.env.example). #5 cần tạo sẵn bucket `lake` trên MinIO ở `core-net`. Khi khởi động bằng Compose chung, không dùng `up --wait` cho các job một lần. Trên volume mới Postgres tự chạy schema rồi nạp seed. Không nạp lại khi khởi động lại.

```bash
docker compose up -d --build postgres kafka connect register-cdc pipeline airflow airflow-scheduler
docker compose ps -a
curl -fsS http://127.0.0.1:28102/health
curl -fsS http://127.0.0.1:28115/connectors/day28-postgres/status
```

Khi cần tài khoản UI, tạo lần đầu bằng CLI tương tác. Lệnh chạy qua entrypoint để dùng đúng DB Postgres và yêu cầu nhập mật khẩu, không dùng mật khẩu mặc định.

```bash
docker compose run --rm --no-deps -e _AIRFLOW_DB_MIGRATE= airflow users create \
  --username admin --firstname Data --lastname Admin --role Admin --email admin@example.invalid
```

## DAG

| DAG | Lịch UTC | Thứ tự gọi HTTP |
|---|---|---|
| `day28_data` | Mỗi phút | bronze → silver → contract → gold → publish |
| `day28_documents` | Mỗi 10 phút | docs_bronze → docs_silver → docs_contract → docs_embed |

Mỗi DAG chỉ chạy một lượt tại một thời điểm, không chạy bù. Task gửi `airflow_run_id` trong JSON, đọc `PIPELINE_TOKEN` lúc chạy và không lưu dữ liệu nghiệp vụ vào XCom. Khi Bronze trả `changed=false`, bốn task còn lại được bỏ qua. HTTP 422 làm task thất bại ngay, không retry. Lỗi kết nối hoặc HTTP 5xx được thử lại tối đa hai lần cách nhau 15 giây.

DAG tài liệu cần các endpoint của #15. Nếu triển khai trước Gateway, tạm pause DAG này rồi unpause sau khi #15 sẵn sàng. Trên máy lite, gọi trực tiếp API theo [pipeline/README.md](../pipeline/README.md).

## Kiểm thử riêng, không dùng DB chung

### Chạy DAG tài liệu với API thật (#15)

Chạy trên project thử nghiệm đã có bốn endpoint `docs_*`, 48 tài liệu nguồn, Postgres với metadata Airflow đã migrate, MinIO có bucket `lake`, pipeline, Qdrant và LiteLLM đã đăng ký khóa cho alias `embed`. Không cần gọi mô hình chat. Dừng lịch tự động của DAG tài liệu trong project thử nghiệm để không có lượt chạy xen giữa. Bài kiểm này cập nhật dữ liệu của project, kể cả xóa các point không còn trong nguồn.

Từ gốc repo, dùng Bash để chạy hai lượt liên tiếp bằng image scheduler với cấu hình của project.

```bash
docker compose --profile full run --rm --no-deps -T airflow-scheduler python - < airflow/tests/documents_live.py
```

Mỗi lượt phải có bốn task thành công. Test đối chiếu các cặp sự kiện OpenLineage theo mã lượt chạy Airflow và mã bước của pipeline. Khi nguồn không đổi, bước `docs_embed` của lượt hai phải ghi 0 point. Để kiểm tra thêm nội dung và quyền truy cập, chạy `pipeline/tests/docs_check.py` theo hướng dẫn của #15.

### Chạy bộ test Data với phản hồi mô phỏng cho DAG tài liệu

Dùng Docker Compose hỗ trợ `!override` (2.24.4+) và Python 3.12+. Chạy từ gốc repo.

```bash
python airflow/tests/run.py --config
python airflow/tests/run.py --services
```

Script tạo project ngẫu nhiên, cấp mật khẩu tạm, dùng cổng localhost ngẫu nhiên và dọn project sau test. DAG dữ liệu chạy bằng `dag.test()` của Airflow với metadata Postgres và gọi pipeline thật. Test kiểm tra publish, nhàn rỗi, hạn mức vượt trần và phục hồi. DAG tài liệu dùng phản hồi HTTP giả lập để kiểm tra thứ tự và xác thực khi chưa có #15. Cờ `--services` kiểm tra thêm healthcheck của webserver và scheduler. Không có cờ này thì chỉ chạy các bài test DAG.
