#!/bin/sh
# Đăng ký virtual key LiteLLM cho từng service (docs/CONVENTIONS.md mục 4).
# Giá trị khóa sinh sẵn trong .env (LITELLM_KEY_*); khóa đã có thì bỏ qua => chạy lại an toàn.
set -eu
URL="${LITELLM_URL:-http://litellm:4000}"
AUTH="Authorization: Bearer ${LITELLM_MASTER_KEY}"

register() { # key alias models(json) budget(rỗng = không giới hạn)
  key=$1 alias=$2 models=$3 budget=$4
  code=$(curl -s -o /dev/null -w '%{http_code}' -H "$AUTH" "$URL/key/info?key=$key")
  if [ "$code" = 200 ]; then echo "= $alias: đã đăng ký"; return; fi
  body="{\"key\":\"$key\",\"key_alias\":\"$alias\",\"models\":$models,\"metadata\":{\"service\":\"$alias\"}"
  [ -n "$budget" ] && body="$body,\"max_budget\":$budget"
  body="$body}"
  curl -fsS -o /dev/null -H "$AUTH" -H 'Content-Type: application/json' -X POST "$URL/key/generate" -d "$body"
  echo "+ $alias: models=$models budget=${budget:-none}"
}

register "$LITELLM_KEY_AGENT_API"     agent-api      '["llm","embed"]' "$AGENT_API_BUDGET"
register "$LITELLM_KEY_RESEARCH"      research-agent '["llm"]'         "$RESEARCH_BUDGET"
register "$LITELLM_KEY_PIPELINE"      pipeline       '["embed"]'       ""
register "$LITELLM_KEY_MCP_KNOWLEDGE" mcp-knowledge  '["embed"]'       ""
