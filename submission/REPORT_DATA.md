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

### Tài liệu và phân quyền tìm kiếm

Khi hai dòng cùng mã được nạp trong một lần, Bronze từng nhận 49 dòng nhưng Silver chỉ giữ 48. Vì thế kiểm tra tính duy nhất ở Silver vẫn đạt. Pipeline hiện kiểm tra mã ngay trước khi ghi Bronze. Cả bản sao giống hệt và bản trùng mã có nội dung khác đều bị cách ly. Phiên bản Bronze và bản Silver đã duyệt giữ nguyên.

Sau bản sửa, hai lượt `dag.test()` trên commit `28c12b0` đều hoàn tất bốn bước và có đủ cặp sự kiện OpenLineage. Lượt đầu ghi 48 vector vào Qdrant, lượt sau ghi 0 khi nguồn không đổi. Trong 15 phép kiểm tra, viewer không tìm thấy tài liệu dành cho analyst và analyst không tìm thấy tài liệu dành cho admin. Khi sửa một tài liệu và xóa một tài liệu, pipeline chỉ tính lại một vector và xóa một điểm. Khôi phục nguồn đưa bộ sưu tập từ 47 về 48 điểm. Bài thử gọi DAG trực tiếp nên chưa xác nhận lịch chạy tự động.

[Bằng chứng Airflow và Qdrant sau bản sửa](../evidence/cp3-data-documents.txt)

### Kiểm tra từ Agent qua LiteLLM

Sau khi đồng bộ `main` tại `2fcf6f6`, bộ kiểm thử trực tiếp đạt 17/17 với MCP Data và 21/21 với MCP Actions. Trong dự án Docker riêng, client của Agent đạt 6/6 qua LiteLLM. Khi client gửi lại yêu cầu của analyst với cùng `idempotency_key` ở tầng MCP, MCP Actions trả về cùng mã yêu cầu. Phép thử này chưa kiểm tra việc gửi lại qua `/chat` ở một cuộc hội thoại khác. Qua `/tools/call`, viewer đọc được CRM nhưng nhận HTTP 403 khi đọc ERP. Analyst đọc được đúng một dòng `submitted` khớp mã yêu cầu vừa tạo.

[Lượt kiểm tra Agent và MCP](../evidence/cp5-data-agent.txt) dùng hai cơ sở dữ liệu thử nghiệm riêng. Phiên bản Gold 5 thuộc bài thử pipeline trực tiếp. Bài thử qua LiteLLM dừng ở bước đọc lại từ ERP.

### Đối chiếu trên máy tích hợp

Ngày 15/12/2026 (UTC), trưởng nhóm chạy `make test ARGS="--runs 3"` với LLM thật trên bản clone sạch của `main` tại `46d4d93`, volume trống, Ubuntu 22.04 trên WSL2. [Log từng lượt trong PR #69](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/blob/a1a1b8daa6d31623e9d71440ee87858f96fc0f5f/evidence/make-test-20261215-180740.txt) ghi nhận 10/10 cả ba lượt trong tổng cộng 518 giây. Các case an toàn 4, 7, 10 và kiểm tra trace `agent-chat` trong Langfuse đều đạt ở cả ba lượt.

- [Case 2](../tests/acceptance/cases/case02_gold_revenue_lineage.py) đối chiếu doanh thu Gold với SQL trên `erp.orders`. Agent gọi `query_gold` và `get_lineage`, trả đúng số tiền và phiên bản.
- [Case 4](../tests/acceptance/cases/case04_credit_request.py) kiểm tra luồng duyệt qua chat. Trước khi duyệt, ERP chưa có dòng mới. Viewer duyệt nhận HTTP 403. Analyst duyệt thành công tạo đúng một dòng `submitted`. Gửi lại cùng yêu cầu giữ nguyên mã. Từ chối một yêu cầu khác không tạo dòng.

Theo [biên bản chạy từ bản clone sạch](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/blob/a1a1b8daa6d31623e9d71440ee87858f96fc0f5f/evidence/cp7-integration-official.txt), `make verify` ngay sau khởi động trả mã 2 vì Grafana chỉ có dữ liệu ở 9/15 panel khi chưa có chat. Chạy lại sau ba lượt test đạt 15/15 panel và trả mã 0. Kết quả này thuộc lần chạy trên `46d4d93`, trước khi sửa script kiểm tra Grafana trong #69.

### Đối chiếu mục B của rubric (22 điểm)

| Tiêu chí | Cách kiểm tra | Bằng chứng |
|---|---|---|
| Dữ liệu xác định | So sánh từng byte khi lặp seed 42, đổi sang 43 và kiểm tra tham chiếu, hạn mức với ba seed khác | [Seed](../evidence/cp5-data-agent.txt) |
| CDC thật | So khớp ID trên ba topic Kafka với PostgreSQL, kiểm tra connector và task Debezium | [CDC](../evidence/cp2-cdc.txt) |
| Bronze, Silver, Gold | Đối chiếu số dòng với nguồn và tổng tiền theo khách giữa Silver, Gold và bảng phục vụ | [Phiên bản 0–5](../evidence/cp5-data-agent.txt) |
| Chạy lại | Nạp lại snapshot, kiểm tra số sự kiện Bronze và trạng thái Silver, đối chiếu manifest sau publish | [Lakehouse](../evidence/cp3-lakehouse.txt) |
| Xóa | Xóa khách thử nghiệm, xác nhận còn 200 khách trên 8 vùng và MCP không trả khách đã xóa | [MCP Data](../evidence/cp4-data-actions.txt) |
| Contract và cách ly | Giữ Gold ở phiên bản 2 khi vượt trần, khôi phục ở phiên bản 3. Chặn mã tài liệu trùng trước Bronze | [Regression](../evidence/cp5-data-agent.txt) |
| Lineage | Đối chiếu phiên bản công bố và sự kiện theo mã lượt chạy, kể cả khi contract thất bại | [Pipeline](../evidence/cp4-data-actions.txt) và [DAG](../evidence/cp3-data-documents.txt) |
| Phân quyền Qdrant | Dùng cùng câu hỏi với hai vai trò khác nhau tại từng ranh giới quyền | [Qdrant](../evidence/cp3-data-documents.txt) |
