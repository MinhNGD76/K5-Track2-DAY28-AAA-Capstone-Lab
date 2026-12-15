# CDC Postgres → Kafka · #9

## Kiểm thử độc lập

Chạy từ thư mục gốc với Docker Compose v2 có `--wait` và Python 3.12+.

```bash
python cdc/test_cdc.py
```

Test tạo project Compose tên ngẫu nhiên, sinh mật khẩu tạm, chỉ mở Connect trên cổng localhost ngẫu nhiên và dọn project cùng volume khi kết thúc. File `test.postgres.yaml` chỉ dành cho test. Script dùng schema #6 và seed #8.

Test đăng ký hai lần cùng cấu hình, kiểm tra connector và task đều RUNNING, đối chiếu từng ID, bảng nguồn và sự kiện snapshot với SQL. Sau đó kiểm tra sự kiện cập nhật hạn mức trong vòng 10 giây kể từ lúc gọi lệnh SQL, tính cả chi phí Docker CLI. Offset cuối của mỗi topic phải bằng số dòng snapshot cộng số lần sửa trên DB mới.

## Ghép vào hệ thống chung

- Chuyển ba service của [compose.yaml](compose.yaml) và volume Kafka vào cấu hình nhóm khi #3 sẵn sàng. Đặt chúng cùng mạng `core-net` với `postgres`, giữ đường dẫn mount [postgres.json](postgres.json) tương ứng thư mục Compose. Kafka chỉ quảng bá `kafka:9092` trong mạng nội bộ. Connect mặc định dùng `127.0.0.1:28115`.
- Truyền cùng `CDC_PASSWORD` cho Postgres và Connect. Worker đọc biến qua EnvVarConfigProvider. Giữ nguyên tham chiếu trong file JSON, tránh thay thế bằng mật khẩu thật.
- Khởi động Postgres với logical WAL và [publication của #6](../postgres/README.md). Chờ Kafka và Connect healthy, [nạp seed #8](../data/README.md) xong mới chạy `docker compose run --rm register-cdc` trong project đã ghép. Profile `register` ngăn đăng ký sớm khi chạy `up`. Lệnh PUT cập nhật connector cùng tên. Kiểm tra thêm trạng thái bất đồng bộ tại `GET /connectors/day28-postgres/status`.
- Giữ volume Kafka và Postgres qua các lần khởi động để giữ offset Connect và replication slot `day28_cdc`. Theo dõi WAL nếu Connect ngừng lâu.

## Giao diện cho #12

| Topic | Bảng nguồn |
|---|---|
| `vin.crm.accounts` | `crm.accounts` |
| `vin.erp.orders` | `erp.orders` |
| `vin.erp.credit_requests` | `erp.credit_requests` |

Mỗi topic có một partition. Key JSON có trường `id`. Value là envelope Debezium JSON trực tiếp, không bọc trong `payload`. Đọc `op` (r/c/u/d), `after` và `source.ts_ms`. Sau delete có thể gặp tombstone với value null.
