# libs/ — module Python dùng chung

## `day28_auth`: JWT và phân quyền (issue #11)

Một bản duy nhất cho agent-api, mcp-data, mcp-knowledge, mcp-actions và research-agent, để lớp kiểm quyền ở agent-api và lớp kiểm lại ở từng MCP server luôn khớp nhau ([CONVENTIONS](../docs/CONVENTIONS.md) mục 3). Phụ thuộc duy nhất là `pyjwt` (đã kiểm với `pyjwt==2.10.1`). Khóa ký đọc từ `JWT_SECRET` (từ 24 ký tự trở lên) lúc gọi hàm, không đọc lúc import.

```python
from day28_auth import issue, verify, require_tool, tools_for, doc_roles_for
from day28_auth import InvalidToken, Forbidden, UnknownTool

token = issue(sub, role)               # HS256, iss=vin-day28; TTL 3600 s, role research 120 s
claims = verify(token)                 # InvalidToken -> 401, Forbidden (role lạ) -> 403
require_tool(claims["role"], tool)     # Forbidden -> 403, UnknownTool -> 404
tools_for(role)                        # tập tool được phép, để lọc danh sách đưa cho mô hình
doc_roles_for(role)                    # các min_role được thấy, để lọc TRONG truy vấn Qdrant
```

| Hàm / hằng | Quy tắc |
|---|---|
| `verify` | Chỉ HS256 (từ chối `alg=none` và mọi thuật toán khác), đúng `iss`, bắt buộc `exp`, `iss`, `sub`, `role`, `role` thuộc {viewer, analyst, admin, research} |
| `TOOL_ROLES` | Ma trận quyền trong CONVENTIONS mục 3, không sửa được lúc chạy. Test so khớp với bảng trong CONVENTIONS, nên khi đổi quyền phải sửa cả hai |
| `doc_roles_for` | viewer < analyst < admin; `research` được coi ngang analyst |

`InvalidToken` kế thừa `jwt.InvalidTokenError`, nên code đang bắt `jwt.InvalidTokenError` vẫn chạy đúng khi đổi sang module này.

### Đưa vào image tự build

Không đổi build context của service. Dùng `additional_contexts` của Compose:

```yaml
# compose.<vai>.yml
  mcp-data:
    build:
      context: ./services/mcp-data
      additional_contexts:
        libs: ./libs
```

```dockerfile
# services/mcp-data/Dockerfile
RUN pip install --no-cache-dir pyjwt==2.10.1      # hoặc thêm vào requirements.txt
COPY --from=libs day28_auth ./day28_auth           # đặt cạnh app.py trong WORKDIR
```

Chạy code ngoài container: `PYTHONPATH=libs python ...`.

### Test

```bash
PYTHONPATH=libs python -m unittest discover -s libs/tests -v
```

`make verify` chạy bộ test này trong container qua `scripts/verify.d/31-auth`, nên máy không cần cài Python.
