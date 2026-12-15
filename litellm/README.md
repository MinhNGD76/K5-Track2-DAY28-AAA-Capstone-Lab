# LiteLLM gateway

LiteLLM `v1.111.0` là cổng duy nhất của hệ tới mô hình và tới công cụ MCP. Cổng host là `127.0.0.1:28108`; trong mạng compose dùng `http://litellm:4000`.

| Đường | Dùng cho | Issue |
|---|---|---|
| `POST /v1/chat/completions`, model `llm` | agent-api, research-agent | #7 |
| `POST /v1/embeddings`, model `embed` (384 chiều) | pipeline (`docs_embed`), mcp-knowledge | #7 |
| `POST /mcp/` (streamable HTTP) | gom 3 MCP server: `mcp_data`, `mcp_knowledge`, `mcp_actions` | #18 |
| `GET /metrics/` (có dấu `/`) | Prometheus, không cần khóa | #7 |

Các file trong thư mục:

- `config.yaml`: alias mô hình và `mcp_servers`. Không chứa bí mật.
- `init-keys.sh`: đăng ký virtual key. Script này được job `litellm-init` chạy lại an toàn mỗi lần `up`.
- `mcp_selftest.py`: bài kiểm #18, chạy bằng `scripts/verify.d/35-mcp-gateway`.

## Gọi công cụ qua `/mcp`

Mỗi request mang hai lớp danh tính:

| Header | Giá trị | Ai kiểm |
|---|---|---|
| `x-litellm-api-key` | `Bearer $LITELLM_KEY_AGENT_API` | LiteLLM: key có quyền thấy server nào |
| `x-mcp-mcp_data-authorization`<br>`x-mcp-mcp_knowledge-authorization`<br>`x-mcp-mcp_actions-authorization` | `Bearer <JWT người dùng>` | Từng MCP server tự verify JWT và `TOOL_ROLES` |

Tên server dùng dấu gạch dưới (`mcp_data`), không dùng gạch ngang, vì LiteLLM `v1.111.0` không nhận tên server chứa `-`. Dấu `-` là ký tự LiteLLM dùng để nối tên server với tên tool. Hệ quả:

- **Tên tool** có dạng `<server>-<tool>`, ví dụ `mcp_data-read_crm` hoặc `mcp_actions-create_credit_request`. Muốn lấy tên ngắn thì cắt phần trước dấu `-` đầu tiên.
- **Header JWT** phải viết đúng `x-mcp-mcp_data-authorization`. Nếu viết `x-mcp-mcp-data-authorization` (gạch ngang), LiteLLM **không chuyển tiếp** và MCP server trả `Unauthorized`. Bài kiểm 35 có thử trường hợp này.
- LiteLLM chỉ chuyển JWT tới đúng server có tên trong header. JWT gửi cho `mcp_data` không đến được `mcp_knowledge`. Vì vậy hãy gửi đủ 3 header, cùng một JWT.
- `/mcp/` chạy không giữ phiên (stateless). Gọi thẳng `tools/list` hoặc `tools/call` cũng được, không bắt buộc `initialize` trước. Client MCP SDK vẫn gửi `initialize` như bình thường.

Quyền của từng key (đặt trong `init-keys.sh`):

| Key | Model | Server MCP thấy được |
|---|---|---|
| agent-api | `llm` | `mcp_data`, `mcp_knowledge`, `mcp_actions` (8 tool) |
| research-agent | `llm` | `mcp_knowledge` (2 tool) |
| pipeline, mcp-knowledge | `embed` | không có (`/mcp/` trả 403) |

Key chỉ quyết định thấy server nào. Quyền gọi từng tool theo vai trò (viewer, analyst, ...) do chính MCP server kiểm. Vì vậy JWT viewer đi qua LiteLLM vẫn bị từ chối `read_erp`.

### curl mẫu (từ host)

```bash
K=$(grep '^LITELLM_KEY_AGENT_API=' .env | cut -d= -f2-)
JWT=$(curl -s -X POST http://127.0.0.1:28101/auth/login -H 'Content-Type: application/json' \
      -d '{"username":"viewer","password":"..."}' | sed 's/.*"access_token":"\([^"]*\)".*/\1/')
# chưa có agent-api thì tự cấp: docker compose exec -T mcp-data python -c "from day28_auth import issue;print(issue('me','viewer'))"

mcp() {  # $1 = body JSON-RPC
  curl -s -X POST http://127.0.0.1:28108/mcp/ \
    -H "x-litellm-api-key: Bearer $K" \
    -H "x-mcp-mcp_data-authorization: Bearer $JWT" \
    -H "x-mcp-mcp_knowledge-authorization: Bearer $JWT" \
    -H "x-mcp-mcp_actions-authorization: Bearer $JWT" \
    -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' -d "$1"
}

mcp '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
mcp '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"mcp_data-read_crm","arguments":{"limit":1}}}'
mcp '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"mcp_data-read_erp","arguments":{"limit":1}}}'
```

Phản hồi có dạng SSE (`event: message` và `data: {...}`). Với JWT viewer, lệnh thứ 3 trả:

```
data: {"jsonrpc":"2.0","id":3,"result":{"content":[{"type":"text","text":"Error executing tool read_erp: Forbidden: vai trò viewer không được gọi read_erp"}],"isError":true}}
```

Kết quả thành công nằm trong `result.structuredContent`. FastMCP bọc danh sách trong `{"result": [...]}`, còn dict thì giữ nguyên. Lỗi có `isError: true` và text bắt đầu bằng `Unauthorized:`, `Forbidden:` hoặc lời mô tả tham số sai.

### Python (MCP SDK, như agent-api)

```python
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

SERVERS = ("mcp_data", "mcp_knowledge", "mcp_actions")
headers = {f"x-mcp-{s}-authorization": f"Bearer {user_jwt}" for s in SERVERS}
headers["x-litellm-api-key"] = f"Bearer {LITELLM_KEY_AGENT_API}"

async with streamablehttp_client("http://litellm:4000/mcp/", headers=headers) as (read, write, _):
    async with ClientSession(read, write) as s:
        await s.initialize()
        tools = await s.list_tools()                       # 8 tool, tên mcp_data-read_crm, ...
        res = await s.call_tool("mcp_data-read_crm", {"limit": 5})
```
