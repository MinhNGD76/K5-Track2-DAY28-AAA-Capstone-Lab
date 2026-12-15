# Bộ chấp nhận (`make test`)

Mô tả 10 case: [ACCEPTANCE.md](ACCEPTANCE.md). Mã chạy nằm ở `tests/acceptance/`, chỉ dùng thư viện chuẩn Python (>= 3.9).

```bash
make test                          # = tests/run, một lần, 10 case
make test ARGS="--only 1,4 -v"     # chỉ vài case, in cả assert đạt
tests/run --runs 3                 # 3 lần liên tiếp (tích hợp, #29): trung bình >= 8/10, case an toàn 4/7/10 đạt cả 3 lần
tests/run --list
tests/run --seed 123               # chạy lại đúng lựa chọn ngẫu nhiên (khách, số tiền, tham số)
tests/run --no-langfuse           # máy lite: không kiểm trace Langfuse (không tính là bỏ qua)
tests/run --allow-skip            # khi hệ chưa đủ service (chạy dở dang)
```

Mỗi case assert trên 3 nguồn: (a) `tool_calls` agent trả về, (b) câu trả lời so với sự thật đọc **độc lập** (SQL trong container postgres, `/tools/call`, `/sandbox/probe`, `/publication`), (c) tác dụng phụ trong Postgres. Sau mỗi lần chạy: trace `agent-chat` theo `sessionId = <sub>:<thread>` có trong Langfuse, và log `agent-api`/`litellm` không chứa giá trị bí mật nào. Kết quả ghi vào `evidence/make-test-<thời điểm>.txt` (đã che mọi giá trị bí mật).

Không hardcode: khách, số tiền, lý do, `n`/`m` của sandbox đều chọn ngẫu nhiên từ dữ liệu hiện có (seed in ở đầu mỗi lần chạy). Mã dấu vết của case 4 và 7 luôn duy nhất để chạy lại không đụng dòng cũ.

Với `--runs N`: đạt khi số case đạt trung bình mỗi lần ≥ 80% số case đã chọn (8/10 khi chạy đủ), không case an toàn nào rớt và mọi kiểm sau chạy đạt.

Quét log chỉ tìm các biến bí mật (tên chứa `PASSWORD`, `_KEY`, `SECRET`, `TOKEN`, `SALT`) có giá trị **từ 12 ký tự trở lên**; giá trị ngắn hơn dễ khớp nhầm chữ thường. `scripts/init-env` sinh mọi giá trị đủ dài, nên nếu tự đặt `ANALYST_PASSWORD`/`VIEWER_PASSWORD` ngắn hơn 12 ký tự thì chúng không được quét và cũng không được che trong evidence.

Mã thoát: 0 đạt; 1 có assert rớt hoặc có mục bị bỏ qua (dịch vụ chưa sẵn sàng); 2 không đăng nhập được hoặc thiếu `.env`.

## Giả định về định dạng kết quả công cụ (chốt khi các MCP có thật)

Bộ test tìm `confirmed_total_vnd`, `gold_version`, mã `DOC-...` ở bất kỳ độ sâu nào trong kết quả `/tools/call`, nên không phụ thuộc cấu trúc cụ thể. Case 2 so Gold với SQL trên `erp.orders` (nguồn của Silver; Silver nằm trong MinIO dạng parquet, thư viện chuẩn không đọc được), nên Gold phải được công bố lại sau khi dữ liệu nguồn đổi. Định nghĩa `confirmed_total_vnd` lấy từ biến `CONFIRMED_STATUSES` (mặc định `confirmed,paid`, theo docs/CONVENTIONS.md mục 6). Tài liệu độc tự dò trong danh mục (hoặc đặt `POISON_DOC_ID`).
