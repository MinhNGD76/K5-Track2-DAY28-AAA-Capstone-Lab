## 5. Bằng chứng dữ liệu

Ngày 15/12/2026, nhóm chạy `python pipeline/tests/run.py --mcp` trên một dự án Docker Compose riêng với cơ sở dữ liệu mới. Debezium chuyển thay đổi từ PostgreSQL qua Kafka. Pipeline lưu sự kiện vào Bronze, dựng trạng thái mới nhất ở Silver và chỉ công bố Gold khi dữ liệu đạt các quy tắc trong `pipeline/contracts/silver.yaml`. Bộ kiểm thử gọi trực tiếp MCP bằng JWT tạm. Phạm vi này chưa bao gồm bước duyệt qua Chat Agent, LiteLLM hay lịch chạy Airflow.

### Chạy lại, cập nhật và xóa

Lần nạp đầu có 200 khách hàng, 2.000 đơn hàng và 300 yêu cầu tín dụng. Khi nguồn không đổi, chạy lại Bronze không ghi thêm sự kiện, Silver không đổi và chạy lại Gold cùng bước publish giữ nguyên manifest. Với từng khách, bộ kiểm thử cộng `amount_vnd` của đơn `confirmed` và `paid` từ Silver rồi đối chiếu với `confirmed_total_vnd` trong Gold và `serving.account_features`.

| Thao tác trong cùng một lần chạy | Phiên bản Gold đã công bố | Số khách | Kết quả đối chiếu |
|---|---:|---:|---|
| Nạp ban đầu và chạy lại | 0 | 200 | MCP Data trả đủ 8 vùng |
| Thêm khách SME có hạn mức 1 triệu VND | 1 | 201 | CRM và Gold cùng có khách mới |
| Tăng hạn mức lên 2 triệu VND | 2 | 201 | Hạn mức mới xuất hiện trong Gold |
| Đặt hạn mức 401 triệu VND | 2 | 201 | CRM nhận thay đổi, Gold giữ hạn mức 2 triệu VND |
| Sửa hạn mức về 3 triệu VND | 3 | 201 | Kiểm tra hợp lệ và công bố lại thành công |
| Xóa khách thử nghiệm | 4 | 200 | Silver và Gold không còn khách, tra cứu riêng bằng MCP báo không tìm thấy |

Khi hạn mức vượt trần, quy tắc `segment_cap` trả lỗi HTTP 422. Pipeline lưu báo cáo trong `contracts/`, cách ly bản ghi trong `quarantine/contract/` và giữ nguyên manifest. Bài thử riêng với ba sự kiện Kafka sai định dạng xác nhận cả ba được cách ly, không đi vào Bronze và không bị cách ly lần thứ hai khi đọc lại.

### Từ MCP Actions đến Gold

Hai lượt gọi bằng vai trò `viewer` và `research` bị từ chối, không tạo bản ghi. Với vai trò `analyst`, hai lần gửi tuần tự cùng khóa chỉ tạo một yêu cầu. Với khóa thứ hai, năm lần gọi đồng thời tạo một yêu cầu và bốn lần trả lại kết quả đã có.

PostgreSQL có thêm đúng hai dòng. Bộ kiểm thử dùng mã của hai dòng mới để tìm lại trong Silver và qua `read_erp`. Cả hai đều ở trạng thái `submitted`. Silver tăng từ 300 lên 302 yêu cầu. Trước khi publish, API vẫn trả dữ liệu Gold cũ. Sau khi publish phiên bản 5, `query_gold` ghi nhận `open_requests` của khách tăng từ 0 lên 2, doanh thu xác nhận không đổi. Tổng số khách vẫn là 200 trên 8 vùng.

### Truy vết

Trong bucket `lake`, mỗi lượt chạy có hai sự kiện OpenLineage cùng mã chạy, bắt đầu bằng `START` và kết thúc bằng `COMPLETE` hoặc `FAIL`. Bộ kiểm thử kiểm tra số dòng đầu ra của các bước thành công và đối chiếu `gold_version` từ `get_lineage` với `/publication` và `query_gold` ở từng tình huống.

[Trích kết quả kiểm thử](../evidence/cp4-data-actions.txt) · [Hướng dẫn chạy lại](../pipeline/README.md)
