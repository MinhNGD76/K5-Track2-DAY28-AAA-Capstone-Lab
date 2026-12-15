# Dữ liệu mẫu · #8

Chạy từ thư mục gốc bằng Python 3.12+ và Bash. Đặt `PG_CONTAINER` là tên container PostgreSQL thử nghiệm đã khởi tạo theo [#6](../postgres/README.md). Nạp bằng admin trên DB lab trước khi bắt đầu snapshot CDC. Không cần cài gói Python hoặc mở cổng DB.

```bash
set -eo pipefail
python -m unittest discover -s data -v
python data/seed.py --seed 28 | docker exec -i "$PG_CONTAINER" psql -X -U postgres -d capstone -f -
docker exec -i "$PG_CONTAINER" psql -X -U postgres -d capstone -f - < data/test_load.sql
```

Script ghi SQL cho psql ra stdout và SHA-256 của chính luồng UTF-8 đó ra stderr. Mặc định seed 28, mốc thời gian cố định 01/12/2026 UTC. Giữ cùng phiên bản Python khi đối chiếu checksum.

Trên DB mới, ba lệnh INSERT phải thêm 200, 2.000 và 300 dòng. Lặp lại lệnh nạp với cùng seed để kiểm tra cả ba trả `INSERT 0 0`. Các ID đã có được giữ nguyên, kể cả khi dữ liệu đã chỉnh sửa. Dòng mẫu bị xóa sẽ được thêm lại, nên tránh chạy loader giữa bài thử CDC delete.

Dùng DB thử nghiệm mới khi đổi seed. Nếu ID yêu cầu cũ trùng nhưng có khóa idempotency khác, giao dịch sẽ bị hủy. Chỉ dùng `test_load.sql` trên dữ liệu mẫu trước khi thêm dữ liệu khác.
