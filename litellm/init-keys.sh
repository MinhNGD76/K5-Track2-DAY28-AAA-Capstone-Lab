#!/bin/sh
# Đăng ký virtual key LiteLLM cho từng service (docs/CONVENTIONS.md mục 4).
# Giá trị khóa sinh sẵn trong .env (LITELLM_KEY_*). Khóa chưa có thì tạo; đã có thì cập nhật
# models và max_budget theo giá trị hiện tại => chạy lại an toàn, đổi ngân sách trong .env có hiệu lực.
# Spend đã tiêu của khóa được giữ nguyên.
set -eu
URL="${LITELLM_URL:-http://litellm:4000}"
AUTH="Authorization: Bearer ${LITELLM_MASTER_KEY}"

register() { # key alias models(json) budget(rỗng = không giới hạn)
  key=$1 alias=$2 models=$3 budget=${4:-null}
  body="{\"key\":\"$key\",\"key_alias\":\"$alias\",\"models\":$models,\"max_budget\":$budget,\"metadata\":{\"service\":\"$alias\"}}"
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "$AUTH" "$URL/key/info?key=$key")
  if [ "$code" = 200 ]; then
    curl -fsS -o /dev/null -H "$AUTH" -H 'Content-Type: application/json' -X POST "$URL/key/update" -d "$body"
    echo "= $alias: cập nhật models=$models budget=$budget"
  else
    curl -fsS -o /dev/null -H "$AUTH" -H 'Content-Type: application/json' -X POST "$URL/key/generate" -d "$body"
    echo "+ $alias: tạo models=$models budget=$budget"
  fi
}

# Quyền tối thiểu: agent-api chỉ gọi llm (embed do mcp-knowledge gọi). Quyền MCP của key bổ sung ở #18.
register "$LITELLM_KEY_AGENT_API"     agent-api      '["llm"]'   "$AGENT_API_BUDGET"
register "$LITELLM_KEY_RESEARCH"      research-agent '["llm"]'   "$RESEARCH_BUDGET"
register "$LITELLM_KEY_PIPELINE"      pipeline       '["embed"]' ""
register "$LITELLM_KEY_MCP_KNOWLEDGE" mcp-knowledge  '["embed"]' ""
