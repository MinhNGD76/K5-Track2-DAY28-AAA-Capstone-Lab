# Điểm vào duy nhất của hệ vin-day28. Chạy ở gốc repo (Linux, macOS, Ubuntu WSL).
#   make up       dựng toàn bộ từ máy trống, chạy lại không hỏng gì
#   make test     bộ chấp nhận 10 case
#   make verify   kiểm từng chặng (scripts/verify.d/*)
# Máy yếu: make up-lite. Chưa có khóa mô hình: SKIP_LLM_CHECK=1 make up
SHELL := /usr/bin/env bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

.PHONY: help init-env models up up-lite test verify demo stop status logs clean

help: ## Danh sách lệnh
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  make %-9s %s\n", $$1, $$2}'

init-env: ## Sinh .env, kiểm .llm.env
	@scripts/init-env $(if $(SKIP_LLM_CHECK),--skip-llm,)

models: ## Tải mô hình embedding vào ./models (một lần; script do Gateway viết, issue #7)
	@if [ -x scripts/download-models ]; then scripts/download-models; \
	else echo "make models: chưa có scripts/download-models (issue #7, Gateway/Tools)"; exit 1; fi

# up: --build để sau git pull vẫn chạy đúng mã mới (image cũ trong cache không bị dùng lại); lớp đã có thì build gần
# như tức thì. BUILDX_NO_DEFAULT_ATTESTATIONS: Docker Desktop gắn provenance có dấu thời gian vào mỗi lần build, ID image
# đổi dù mọi layer lấy từ cache, nên compose tạo lại 11 container (cả postgres) mỗi lần make up. Tắt thì ID ổn định.
up: init-env ## Dựng và chờ mọi service sẵn sàng (idempotent)
	@scripts/check-compose
	@if [ -x scripts/download-models ] && grep -qE '^COMPOSE_PROFILES=.*\bfull\b' .env && [ -z "$$(ls -A models 2>/dev/null)" ]; then $(MAKE) --no-print-directory models; fi
	BUILDX_NO_DEFAULT_ATTESTATIONS=1 docker compose up -d --build --remove-orphans
	@scripts/wait-ready

up-lite: ## Như up, cho máy yếu (compose.dev-lite.yml, không Airflow/Langfuse)
	@scripts/init-env --lite $(if $(SKIP_LLM_CHECK),--skip-llm,)
	@$(MAKE) --no-print-directory up

test: ## Bộ chấp nhận (issue #28)
	@if [ -x tests/run ]; then tests/run $(ARGS); \
	else echo "make test: chưa có tests/run (issue #28)"; exit 1; fi

demo: ## Demo end-to-end: đổi CRM -> Gold -> hỏi -> duyệt -> trace (SỬA dữ liệu thật; ARGS="--pause")
	@python3 scripts/demo $(ARGS)

verify: ## Chạy lần lượt scripts/verify.d/* (mỗi người thêm script kiểm của mình)
	@fail=0; for s in scripts/verify.d/*; do \
	  [ -x "$$s" ] || continue; echo "== $$s"; "$$s" || fail=1; \
	done; exit $$fail

stop: ## Dừng container, giữ dữ liệu
	docker compose stop

status: ## Trạng thái container
	@docker compose ps -a

logs: ## Log (make logs S=minio để lọc theo service)
	docker compose logs --tail 100 -f $(S)

clean: ## Xóa container VÀ dữ liệu (cần CONFIRM=1)
	@[ "$(CONFIRM)" = 1 ] || { echo "make clean xóa mọi dữ liệu. Chạy: make clean CONFIRM=1"; exit 1; }
	docker compose down --volumes --remove-orphans
