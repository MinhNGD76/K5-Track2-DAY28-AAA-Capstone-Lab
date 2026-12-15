# Demo Data — từ thay đổi trong CRM đến Gold và MCP

## Trước buổi demo

Chạy lệnh sau từ gốc repo trên máy có Docker Compose. Lần đầu cần thời gian tải image. Project thử nghiệm có PostgreSQL và volume riêng, tự dọn sau khi chạy. Không cần khóa chat. Mở terminal đủ rộng để thấy cả dòng `Demo`.

```bash
python -X utf8 -u pipeline/tests/run.py --mcp
```

## Trình bày trong ba phút

| Thời điểm | Chỉ vào đầu ra | Lời dẫn |
|---|---|---|
| 0:00 | `Connector and task RUNNING`, `Snapshot and replay` | Debezium đọc thay đổi PostgreSQL qua Kafka. Lần chạy lại không thêm bản sao. Đây là phiên bản Gold ban đầu. |
| 0:30 | `Demo insert` và `Demo update` | Theo dõi cùng mã khách được sinh trong lần chạy. Hạn mức tăng từ 1 lên 2 triệu đồng. MCP đọc CRM và Gold, rồi đối chiếu phiên bản với lineage. |
| 1:00 | `Over-cap: 422` và `Demo invalid` | CRM nhận 401 triệu, vượt trần SME. Dòng lỗi bị cách ly. Gold vẫn trả 2 triệu và giữ phiên bản ngay trước lỗi. |
| 1:30 | `Demo repair` và `Demo delete` | Sửa về 3 triệu để xuất bản phiên bản tiếp theo. Sau khi xóa khách thử nghiệm, cả CRM và Gold đều không trả khách này. |
| 2:00 | `Actions: Silver requests` và `MCP actions OK` | Với một khách khác, hai khóa tạo hai yêu cầu. Gửi lặp cùng khóa không tăng số dòng. Sau publish, số yêu cầu mở tăng hai, doanh thu xác nhận giữ nguyên. |
| 2:40 | `Quarantine, lineage and metrics OK` và mã thoát 0 | Kiểm tra đã đối chiếu dữ liệu qua MCP, API pipeline và bảng phục vụ. Nếu lệnh lỗi, dừng ở bước đó và giữ log để xử lý. |

## Bàn giao cho phần demo tích hợp của #30

Lệnh trên dọn DB sau khi chạy. Không dùng lại mã khách từ log đó trong hệ thống chung.
Trên máy tích hợp dùng dữ liệu thử, chọn một khách đang tồn tại bằng `read_crm`. Ghi lại hạn mức, `gold_version` và `open_requests` qua `query_gold`. Nhờ người vận hành thay đổi hạn mức trong CRM trong phạm vi hợp lệ, chờ DAG `day28_data` hoàn tất rồi kiểm tra lại giá trị và phiên bản qua `query_gold` và `get_lineage`.

1. Dùng tài khoản analyst hỏi “Hạn mức hiện tại và doanh thu xác nhận của khách <mã khách> là bao nhiêu?” Đối chiếu với Gold vừa công bố.
2. Yêu cầu nâng hạn mức với số tiền hợp lệ và lý do riêng cho buổi demo. Dừng tại bước chờ duyệt, kiểm tra ERP chưa có dòng mới cho lý do đó.
3. Sau khi người duyệt đồng ý, đối chiếu đúng một mã yêu cầu `submitted` trong ERP. Sau lần publish tiếp theo, kiểm tra số yêu cầu mở tăng một.
4. Mở trace `agent-chat` theo `sessionId` của hội thoại trong Langfuse. Che thông tin nhạy cảm khi chụp ảnh. Đây là phần chạy trực tiếp trên máy tích hợp, tách khỏi bài thử Docker ở trên.

## Kiểm tra nhanh khi tìm tài liệu trả 502

Trên hệ đang chạy, từ Bash tại gốc repo, dùng lệnh chỉ đọc dưới đây. Script đăng nhập analyst trong container, gọi `/tools/call` và đối chiếu kết quả tìm kiếm với nội dung lấy theo mã.

```bash
docker compose exec -T agent-api python - < pipeline/tests/knowledge_live.py
```

- Nếu lỗi ở `embed`, kiểm tra LiteLLM, khóa của MCP Knowledge, TEI ở profile lite hoặc vLLM ở profile full. Đợi dịch vụ embedding sẵn sàng. API health của Agent chưa xác nhận được bước này.
- Nếu thiếu collection `docs`, kiểm tra bốn task của `day28_documents`. Đợi `docs_embed` hoàn tất rồi chạy lại phép thử. Kiểm tra lỗi contract trước khi thử nạp lại.
- Nếu cả hai truy vấn đạt mà chat vẫn thiếu trích dẫn, kiểm tra `tool_calls` và câu trả lời trong trace. Phép thử chỉ đọc không đánh giá khả năng chống prompt injection của mô hình.

[Kết quả đối chiếu từng bước](../evidence/cp5-data-integration.txt)
