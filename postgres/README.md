# Postgres · #6

Trên volume mới của `pgvector/pgvector:pg16`, đặt `postgres -c wal_level=logical` và mount riêng `postgres/init` vào `/docker-entrypoint-initdb.d:ro`. Dùng admin mặc định `postgres`, ánh xạ `PG_ADMIN_PASSWORD` sang `POSTGRES_PASSWORD`. Có thể đặt `POSTGRES_DB=capstone` hoặc giữ mặc định.

Truyền đủ `CDC_PASSWORD`, `INGEST_DB_PASSWORD`, `APP_DB_PASSWORD`, `AIRFLOW_DB_PASSWORD`, `LITELLM_DB_PASSWORD`, `LANGFUSE_DB_PASSWORD`, `AGENT_DB_PASSWORD` từ môi trường theo [.env.example](../.env.example). Script chỉ chạy một lần trên cluster mới. Khi đổi schema trên volume có dữ liệu, dùng migration riêng.

Kiểm tra trên DB thử nghiệm trống sau khi khởi tạo, trước khi chạy CDC. Lệnh sau dùng shell Bash và tên container trong biến `PG_CONTAINER`.

```bash
docker exec "$PG_CONTAINER" pg_isready -U postgres -d capstone
docker exec -i "$PG_CONTAINER" psql -X -U postgres -d capstone -f - < postgres/test.sql
```

Test chạy trong transaction rồi rollback. Trần phân khúc thuộc contract #13 để kiểm thử quarantine. Bảng serving độc lập với FK nguồn để giữ phiên bản đã công bố khi nguồn thay đổi.
