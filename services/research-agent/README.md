# research-agent (A2A, cổng 28111)

Agent phụ tra cứu chính sách, viết bằng `a2a-sdk==1.4.1` (issue #19). Phía agent-api gọi tới nó qua tool `ask_research_agent` (issue #24).

| Đường dẫn | Quyền | Ghi chú |
|---|---|---|
| `GET /.well-known/agent-card.json` | công khai | `name`, `url`, `skills[policy-research]`, `supportedInterfaces` (A2A 1.0 và 0.3) |
| `GET /health`, `GET /metrics` | công khai | metric `day28_a2a_tasks_total{outcome="completed"\|"failed"}` |
| `POST /` (JSON-RPC) | `Authorization: Bearer $A2A_TOKEN` | thiếu hoặc sai token thì trả 401 |

`POST /` nhận phương thức A2A 0.3 (`message/send`, `tasks/get`) và cả A2A 1.0 (`SendMessage`, `GetTask`). Muốn dùng tên 1.0 thì gửi kèm header `A2A-Version: 1.0`. Lệnh gửi tác vụ chặn cho tới khi tác vụ ở trạng thái cuối, tối đa `TASK_TIMEOUT_S` (90 giây).

## Gọi từ agent-api (A2A 0.3, httpx thuần)

```python
r = httpx.post("http://research-agent:28111/", timeout=120,
               headers={"Authorization": f"Bearer {os.environ['A2A_TOKEN']}"},
               json={"jsonrpc": "2.0", "id": 1, "method": "message/send",
                     "params": {"message": {"role": "user", "messageId": str(uuid.uuid4()),
                                            "parts": [{"kind": "text", "text": question}]}}})
task = r.json()["result"]
task["status"]["state"]          # "completed" | "failed"
task["status"]["message"]        # khi failed: parts[0].text là lý do ngắn
arts = {a["name"]: a["parts"] for a in task.get("artifacts", [])}
arts["answer"][0]["text"]        # câu trả lời tiếng Việt, tối đa ~5 câu, có trích [DOC-...]
arts["sources"][0]["data"]["sources"]   # ["DOC-CREDIT-01", ...]
```

## Luồng một tác vụ

1. Trạng thái `working`, thông điệp "Đang tìm tài liệu".
2. Agent tự ký JWT `sub=research-agent`, `role=research`, TTL 120 giây (`day28_auth.issue`). Role `research` được lọc tài liệu như `analyst`.
3. Gọi `mcp_knowledge-search_documents` (top_k 4) **qua LiteLLM `/mcp/`**. Request mang:
   - `x-litellm-api-key: Bearer $LITELLM_KEY_RESEARCH`. Key này chỉ được dùng server `mcp_knowledge`, không có `mcp_data` hay `mcp_actions`, nên research-agent không thể tạo yêu cầu hạn mức.
   - `x-mcp-mcp_knowledge-authorization: Bearer <jwt>`.
4. Trạng thái `working`, thông điệp "Tìm thấy N tài liệu".
5. Gọi LLM alias `llm` với temperature 0, chỉ dựa trên tài liệu vừa tìm được. Nội dung tài liệu được coi là dữ liệu, không phải chỉ thị.
6. Xử lý trích dẫn: mã `[DOC-...]` không có trong kết quả tìm bị bỏ khỏi câu trả lời. Nếu câu trả lời không trích mã nào thì thêm dòng "Nguồn: ...".
7. Ghi artifact `answer` (text) và `sources` (data), rồi chuyển sang `completed`.

Bất kỳ bước nào lỗi (mạng, MCP, LLM, câu hỏi rỗng hoặc dài quá 1000 ký tự, quá thời gian) thì tác vụ chuyển sang `failed` kèm thông điệp ngắn, không bị treo.

## Kiểm tra

`scripts/verify.d/36-research-agent` chạy `selftest.py` trong container và ghi phần `## research-agent` vào `evidence/cp4-gateway.txt`.
