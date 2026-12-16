# Bàn giao Data cho kiểm thử và báo cáo

Các ô đã đánh dấu dựa trên log của trưởng nhóm tại commit `a1a1b8d` trong [PR #69](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/pull/69). Các ô còn trống là việc cần đối chiếu khi chốt bản nộp.

## #29 — Chạy từ máy trống

- [x] Đối chiếu [biên bản CP7](../evidence/cp7-integration-official.txt) với bản chạy `46d4d93`. Project riêng, volume trống, `make models` mất 72 giây, `make up` mất 340 giây, 25/25 dịch vụ sẵn sàng.
- [x] Kiểm tra [ba lượt liên tiếp](../evidence/make-test-20261215-180740.txt) với seed 1797357542, 1797357543 và 1797357544. Mỗi lượt đạt 10/10, vượt ngưỡng 8/10. Case 4, 7, 10, trace và kiểm tra log đều đạt.
- [x] Biên bản ghi nhận kết quả quét bí mật và đủ bốn thành viên. Khi đếm đóng góp Data, gộp hai tên Git `NhMinh-2610` và `Nguyễn Nhật Minh`.
- [x] **Trưởng nhóm** đã đo lại RAM đủ 22 container ([cp7-ram.txt](../evidence/cp7-ram.txt), bảng ở mục 3 của [báo cáo](../submission/REPORT.md)). Việc này là yêu cầu bắt buộc của #29 và [mục 3 trong mẫu báo cáo](../REPORT_TEMPLATE.md). CP7 ghi tổng 8,63 GiB cho 22 container nhưng chỉ liệt kê số đo riêng của 8 container. Nếu đo lại, lưu riêng thời điểm, commit và đầu ra `docker stats --no-stream --format "table {{.Name}}\t{{.MemUsage}}"` sau test. Không ghép số đo khác lượt vào tổng cũ.
- [x] **Data** đã đối chiếu cả hai log trên `main` tại `8fd2e87` sau khi #69 merge. Nội dung khớp với `a1a1b8d`. Trong lần chạy trên `46d4d93`, Grafana có dữ liệu ở 9/15 panel trước khi có chat và 15/15 sau test.

## #30 — Báo cáo và demo

- [ ] **Data và trưởng nhóm** đối chiếu [mục 5](../submission/REPORT_DATA.md) với [mẫu báo cáo](../REPORT_TEMPLATE.md) sau khi ghép vào `submission/REPORT.md`. Giữ bảng replay, xóa, lỗi 422 giữ Gold v2, sửa và công bố v3, lineage. Chỉ dùng các số phiên bản này cho bài thử độc lập.
- [ ] **Data** cung cấp hai lỗi dưới đây cho mục 9. Trưởng nhóm đối chiếu với danh sách ít nhất năm lỗi của cả nhóm để tránh đếm trùng.
- [ ] **Data** chọn khách trên hệ tích hợp theo [kịch bản demo](DATA-DEMO.md). Ghi hạn mức, phiên bản và số yêu cầu mở trước khi đổi CRM. Sau DAG, kiểm tra hạn mức mới, phiên bản tăng và khớp lineage. Đối chiếu câu trả lời của Agent với Gold.
- [ ] **Data và Agent** dùng lý do riêng cho yêu cầu thử. Kiểm tra ERP có 0 dòng khớp trước duyệt, 1 dòng `submitted` sau duyệt và vẫn cùng mã khi gửi lại. Sau publish, số yêu cầu mở của khách tăng 1 nếu không có thay đổi đồng thời.
- [x] **Trưởng nhóm** chụp Grafana và trace `agent-chat` đúng phiên theo `sessionId`. Che khóa, token và thông tin khách trước khi đưa ảnh vào báo cáo.

### Hai lỗi Data đã xử lý

| Hiện tượng | Nguyên nhân | Cách sửa và kiểm tra lại |
|---|---|---|
| Bronze nhận 49 dòng nhưng Silver còn 48, contract vẫn đạt | Hai tài liệu cùng mã trong một lượt bị gộp khi Silver chọn bản mới nhất | Chặn mã trùng trước khi ghi Bronze. Thử bản sao giống hệt và bản khác nội dung, kiểm tra cách ly và phiên bản không đổi trong [log tài liệu](../evidence/cp3-data-documents.txt). |
| Bài thử MCP trên bản clone thiếu `A2A_TOKEN` dừng khi đọc cấu hình | Compose kiểm tra cả biến Gateway dù bài thử gọi MCP trực tiếp | [Bộ chạy thử](../pipeline/tests/run.py) sinh token tạm khi dùng `--mcp`. Chạy lệnh đầu trong [hướng dẫn demo](DATA-DEMO.md) trên bản clone không có file env, kiểm tra mã thoát 0. |
