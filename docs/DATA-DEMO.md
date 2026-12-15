# Demo Data — từ thay đổi trong CRM đến Gold và MCP

## Trước buổi demo

Chạy lệnh sau từ gốc repo trên máy có Docker Compose. Lần đầu cần thời gian tải image. Project thử nghiệm có PostgreSQL và volume riêng, tự dọn sau khi chạy. Trên bản clone mới, lệnh này tự cấp các khóa tạm, kể cả `A2A_TOKEN` để Compose đọc được cấu hình Gateway. Không cần `.env`, `.llm.env` hay dịch vụ research-agent cho bài thử này. Mở terminal đủ rộng để thấy cả dòng `Demo`.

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

Phần này cần hệ tích hợp đang chạy. Khi dựng hệ từ bản clone mới, dùng `scripts/init-env` để tạo `.env` và kiểm tra `.llm.env`. Nếu chỉ chuẩn bị cấu hình mà chưa dùng mô hình chat, có thể dùng `scripts/init-env --skip-llm`. Lệnh đó không khởi động dịch vụ.

Từ Bash tại gốc repo, dùng lệnh chỉ đọc dưới đây. Script đăng nhập analyst trong container, gọi `/tools/call` và đối chiếu kết quả tìm kiếm với nội dung lấy theo mã.

```bash
docker compose exec -T agent-api python - < pipeline/tests/knowledge_live.py
```

- Nếu Agent trả 502 kèm `LiteLLM embed trả HTTP 400` hoặc `413`, thử rút gọn câu hỏi, chỉ giữ điều khoản cần tra cứu. Nếu câu ngắn vẫn lỗi, kiểm tra định dạng yêu cầu và log LiteLLM. Riêng mã 400 chưa đủ để kết luận truy vấn quá dài.
- Với `embed` trả 401 hoặc 403, kiểm tra quyền dùng mô hình của khóa MCP Knowledge. Với 429, kiểm tra hạn mức và tần suất gọi LiteLLM.
- Nếu gặp `ReadTimeout` khi gọi `embed`, kiểm tra LiteLLM và dịch vụ embedding như bên dưới. API health của Agent chưa xác nhận được bước này.
- Nếu thiếu collection `docs`, kiểm tra bốn task của `day28_documents`. Đợi `docs_embed` hoàn tất rồi chạy lại phép thử. Kiểm tra lỗi contract trước khi thử nạp lại.
- Nếu cả hai truy vấn đạt mà chat vẫn thiếu trích dẫn, kiểm tra `tool_calls` và câu trả lời trong trace. Phép thử chỉ đọc không đánh giá khả năng chống prompt injection của mô hình.

### Khi nào nên rút gọn câu hỏi?

MCP Knowledge cho phép tới 1.000 ký tự, nhưng [MiniLM trong cấu hình của nhóm chỉ nhận 128 token](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/pull/65#pullrequestreview-6356055029). Câu hỏi tiếng Việt dài **khoảng 480 ký tự đã có thể vượt giới hạn**. Nếu gặp lỗi, thử rút gọn còn khoảng 350 ký tự. Số token phụ thuộc vào nội dung nên mốc này chỉ mang tính tham khảo.

Nhóm lấy phần đầu của từng trường `content` đủ dài trong `data/documents/policies.json` và đếm bằng tokenizer MiniLM, giữ cả token đặc biệt và tắt cắt ngắn tự động.

| Số ký tự đầu mỗi mẫu | Số token | Số mẫu vượt 128 token |
|---|---|---|
| 350 | 76–127 | 0/21 |
| 400 | 91–141 | 2/16 |
| 450 | 105–146 | 2/11 |
| 480 | 113–152 | 4/8 |

### Kiểm tra embedding khi dịch vụ khởi động lại liên tục

Với profile full, chạy các lệnh sau. Với profile lite, thay `vllm-embedding` bằng `tei-embedding`.

```bash
docker compose ps -a vllm-embedding
docker compose ps -aq vllm-embedding | xargs -r docker inspect --format 'restarts={{.RestartCount}} status={{.State.Status}}'
docker compose logs --tail 80 vllm-embedding
```

Nếu số lần khởi động lại tiếp tục tăng, xem lỗi khởi động đầu tiên. Trên máy tích hợp, nhóm từng đặt độ dài đầu vào 512 token trong khi vLLM nhận giới hạn 128 và chỉ có 64 MiB bộ nhớ chia sẻ khi cần 160 MiB. Đối chiếu cấu hình thực tế của profile full với [bản sửa #64](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/pull/64) (`--max-model-len=128`, `shm_size: 256m`). Che khóa trước khi chia sẻ log.

Khi embedding đã hoạt động, kiểm tra lại `docs_embed` và chạy lại phép thử chỉ đọc.

[Kết quả đối chiếu từng bước](../evidence/cp5-data-integration.txt)
