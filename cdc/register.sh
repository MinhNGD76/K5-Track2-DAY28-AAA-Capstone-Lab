#!/usr/bin/env bash
# Đăng ký (PUT) connector day28-postgres, rồi chờ connector và mọi task RUNNING.
# Kafka Connect không tự chạy lại task đã FAILED. Khi postgres khởi động lại, task chết với
# "Couldn't obtain encoding for database" và CDC dừng hẳn, dù PUT lại cùng cấu hình vẫn thành công.
# Script này chạy lại task FAILED, và thoát mã khác 0 nếu không về được RUNNING, để make up báo lỗi
# thay vì báo sẵn sàng trong khi CDC đã chết.
set -euo pipefail
URL=${CONNECT_URL:-http://connect:8083}/connectors/day28-postgres
CONFIG=${CONFIG_FILE:-/config/postgres.json}
WAIT_S=${REGISTER_WAIT_S:-90}

curl --fail --silent --show-error --output /dev/null --retry 5 --retry-connrefused --max-time 30 \
  -X PUT -H "Content-Type: application/json" --data-binary "@$CONFIG" "$URL/config"
echo "register-cdc: đã PUT cấu hình"

restarted=0
for ((i = 0; i < WAIT_S / 3; i++)); do
  status=$(curl --silent --max-time 10 "$URL/status" || true)
  # Trạng thái đầu tiên là của connector, các trạng thái sau là của từng task.
  mapfile -t st < <(grep -o '"state": *"[A-Z_]*"' <<<"$status" | sed 's/.*"\([A-Z_]*\)"$/\1/')
  states="${st[*]:-}"
  bad=0
  for t in "${st[@]:1}"; do [ "$t" = RUNNING ] || bad=1; done
  if [ "${st[0]:-}" = RUNNING ] && [ "${#st[@]}" -gt 1 ] && [ "$bad" = 0 ]; then
    echo "register-cdc: connector RUNNING, task: ${st[*]:1}"
    exit 0
  fi
  if grep -q FAILED <<<"$states" && [ "$restarted" -lt 3 ]; then
    echo "register-cdc: có FAILED ($states), chạy lại connector và task lỗi"
    # Connect trả 409 khi đang rebalance (hay gặp ngay sau PUT cấu hình đã đổi): không thoát, thử lại ở vòng sau.
    curl --fail --silent --show-error --output /dev/null --max-time 30 \
      -X POST "$URL/restart?includeTasks=true&onlyFailed=true" \
      || echo "register-cdc: restart lỗi, thử lại ở vòng sau"
    restarted=$((restarted + 1))
  fi
  sleep 3
done
echo "register-cdc: LỖI: sau ${WAIT_S}s connector chưa RUNNING (trạng thái: ${states:-không đọc được})" >&2
grep -o '"trace":"[^"]\{0,300\}' <<<"$status" | head -2 >&2 || true
exit 1
