# Kế hoạch Data của Nguyễn Nhật Minh

Ngày rà soát 15/12/2026 · GitHub `NhMinh-2610` · Nhánh `NguyenNhatMinh`

[PR #35](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/pull/35) đã đóng #6, #8, #9, #12 và #13. Phần #14 có [hướng dẫn chạy và kiểm thử](../airflow/README.md). Theo [phân công #31](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/issues/31), ưu tiên đưa dữ liệu từ Postgres đến Gold để Gateway tích hợp `mcp-data` (#16). Phần Data đóng góp vào mục B (22 điểm), cùng với phần Qdrant của Gateway.

## Thứ tự thực hiện

| Chặng | Issue | Điều kiện bắt đầu tích hợp | Kết quả bàn giao |
|---|---|---|---|
| CP1 | [#6 Postgres](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/issues/6) | #3 có khung Compose | DB, phân quyền, schema, publication |
| CP2 | [#8 Dữ liệu mẫu](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/issues/8) | #6 | Bộ sinh theo seed, checksum và lệnh nạp |
| CP2 | [#9 CDC](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/issues/9) | #8 đã nạp | Snapshot và luồng thay đổi từ 3 bảng |
| CP3 | [#12 Bronze và Silver](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/issues/12) | #9 và bucket lake từ #5 | API pipeline, Delta, lineage và điểm tích hợp #15 |
| CP3 | [#13 Contract và Gold](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/issues/13) | #12 | Chặn dữ liệu sai, công bố Gold và API đọc cho #16 |
| CP3 | [#14 Airflow](https://github.com/MinhNGD76/K5-Track2-DAY28-AAA-Capstone-Lab/issues/14) | Viết DAG sau #12, kiểm thử đủ với #13 và #15 | Hai DAG chạy trên máy tích hợp |

### Điểm ghép với nhóm

- Data dùng `compose.data.yml` và `scripts/verify.d/20-data`. Trên volume mới chỉ cần chạy init của Postgres một lần.
- Gold tính cả đơn `confirmed` và `paid` cho số đơn và `confirmed_total_vnd`. Gateway dùng cùng định nghĩa cho #16 theo [API đọc](../pipeline/README.md).
- Đã thử DAG tài liệu với bốn endpoint thật của PR #51 trong project riêng, dùng 48 tài liệu từ #10. Xem [kết quả tích hợp](../evidence/cp3-data-documents.txt) và [cách chạy lại](../airflow/README.md). Bronze kiểm tra trùng mã trong cùng file trước khi Silver chọn bản mới nhất.

## Checklist triển khai và nghiệm thu

### CP1 · #6

- [x] Dùng `pgvector/pgvector:pg16`, bật `wal_level=logical`, tạo DB `capstone`, `airflow`, `litellm`, `langfuse`, `agent`. Lấy mật khẩu từ môi trường. Gán quyền riêng cho `airflow`, `litellm`, `langfuse`, `agent_state` trên DB tương ứng.
- [x] Tạo `crm.accounts`, `erp.orders`, `erp.credit_requests`, `serving.account_features` theo [DATA-SPEC](DATA-SPEC.md). Kiểm tra CHECK, FK và UNIQUE cho `idempotency_key`. Đặt trần phân khúc ở contract để có thể thử dữ liệu vượt trần qua CDC.
- [x] Kiểm tra `pg_isready`, `SHOW wal_level`, `\dx` và đúng ba bảng nguồn trong `day28_publication`. Thử bằng từng vai trò. `cdc` có REPLICATION và SELECT nguồn, `ingest` ghi serving, `agent_app` đọc ba schema và chỉ được INSERT vào bảng yêu cầu. Xác nhận UPDATE và DELETE bị từ chối.
- [x] Lưu kết quả thật vào `evidence/cp1-postgres.txt`.

### CP2 · #8 và #9

- [x] #8 sinh 200 công ty hư cấu thuộc 8 vùng, 2.000 đơn, 300 yêu cầu. Tiền là bội của một triệu VND. Kiểm tra trần SME 400 triệu, mid 2 tỷ, enterprise 10 tỷ. So checksum hai lần cùng seed, thử seed khác và nạp lặp hai lần để kiểm tra số dòng, khóa ngoại và hạn mức.
- [x] #9 chạy Kafka 3.9.1 KRaft một node, Connect 3.2.0.Final cổng 28115. Dùng `register-cdc` một lần sau khi nạp, giới hạn connector vào ba bảng của publication. Kiểm tra connector và task đều RUNNING.
- [x] Đối chiếu snapshot với SQL theo từng topic `vin.crm.accounts`, `vin.erp.orders`, `vin.erp.credit_requests`. Chọn khách từ dữ liệu hiện có, đổi hạn mức hợp lệ và đo thời gian đến khi nhận đúng sự kiện. Lưu checksum, số dòng, trạng thái và độ trễ ở `evidence/cp2-cdc.txt`.

### CP3 · #12

- [x] Dựng FastAPI Python 3.12 với DuckDB, deltalake, PyArrow, cổng 28116. Kiểm tra `/health`, `/metrics`, xác thực Bearer `PIPELINE_TOKEN` và body chứa `airflow_run_id` cho `POST /steps/{step}`.
- [x] Bronze chỉ append vào `bronze/cdc`. Đọc từ offset cuối + 1 theo topic với một partition mỗi topic. Cách ly envelope lỗi. Chạy lại khi hết sự kiện phải trả `changed:false` và giữ số dòng.
- [x] Silver bỏ tombstone, chọn offset mới nhất theo khóa trong từng bảng rồi loại `op=d`. Thử thêm, sửa, xóa một khách không có bản ghi phụ thuộc. Kiểm tra khách đã xóa không xuất hiện lại khi chạy lại.
- [x] Ghi OpenLineage START và COMPLETE hoặc FAIL cho từng bước, kèm số dòng đầu ra. Kiểm tra `day28_pipeline_steps_total` và `day28_pipeline_cdc_delay_seconds`.

### CP3 · #13

- [x] Viết ít nhất 15 kiểm tra SQL trong YAML, đếm vi phạm về khóa, trường trống, miền giá trị, tiền, trần phân khúc, FK, bảng rỗng và tài liệu. Tách 5 phép kiểm tài liệu cho #15.
- [x] Ghi báo cáo vào `contracts/` mỗi lượt. Khi sai, ghi quarantine và trả 422. Khi đạt, tổng hợp đơn và yêu cầu riêng trước khi JOIN để tránh nhân số tiền. Ghi Delta `account_facts` và `region_summary`.
- [x] Trong một transaction, upsert serving kèm `gold_version` và loại khách đã xóa. Sau commit mới ghi `manifests/latest.json`. Kiểm tra API theo phiên bản đã công bố tại `/publication`, `/facts/{account_id}`, `/gold/region_summary`, `/tables` và `/lineage/events`. Đối chiếu `day28_pipeline_gold_version` và `day28_pipeline_published_seconds`.

### CP3 · #14

- [x] Dùng Airflow 2.11.1 Python 3.11, LocalExecutor, DB airflow, webserver 28102 và scheduler. DAG chỉ gọi HTTP, đặt `max_active_runs=1`, retry hai lần cho lỗi tạm thời.
- [x] Mỗi phút chạy `cdc_to_bronze → bronze_to_silver → contract_check → silver_to_gold → publish`. ShortCircuit khi không đổi. Với 422, fail ngay và kiểm tra `silver_to_gold` ở trạng thái `upstream_failed`.
- [x] Mỗi 10 phút chạy `docs_bronze → docs_silver → docs_contract → docs_embed`.
- [x] Kiểm tra hai lượt DAG tài liệu với endpoint thật của PR #51, LiteLLM, TEI và Qdrant.
- [x] Kiểm tra nguồn trùng mã cùng nội dung và khác nội dung. Cả hai bị chặn trước khi ghi Bronze.

## Kiểm thử trước khi bàn giao

Chạy các bước HTTP thủ công trên máy Data với Postgres, Kafka, Connect, MinIO và pipeline. Sau đó lặp lại trên máy tích hợp của trưởng nhóm bằng DAG thật. Chọn ID và giá trị từ dữ liệu đang chạy.

| Thao tác | Kết quả phải quan sát |
|---|---|
| Ghi lại phiên bản ban đầu, chạy lại khi nguồn đứng yên | Bronze không trùng, DAG dừng sớm, Gold giữ phiên bản |
| Sửa hạn mức hợp lệ | Sau 1–2 phút, phiên bản tăng, API và serving khớp nguồn |
| Đặt hạn mức vượt trần | 422, có báo cáo và quarantine, Gold, serving và manifest giữ nguyên |
| Sửa lại hợp lệ rồi xóa khách thử nghiệm | Công bố lại thành công, khách đã xóa biến mất khỏi Silver, Gold và serving |
| Chạy case 2 cùng Gateway và Agent | SQL Silver, `query_gold` và câu trả lời khớp số tiền, phiên bản và lineage |

Lưu đầu ra CP3 vào `evidence/cp3-lakehouse.txt`, ghép cùng phần Qdrant của Gateway. Loại bí mật khỏi log. Trưởng nhóm `MinhNGD76` review các PR Data. Theo #31, Minh review chéo PR của Agent, phối hợp xử lý lỗi khi trưởng nhóm chạy `make test` ba lần và bổ sung số đo thực tế cho báo cáo.
