# Compose: cách ghép file, profile, thêm service

Giao ước tên service, cổng, mạng: [CONVENTIONS](CONVENTIONS.md) mục 1. File này nói cách **viết** service vào khung.

## File và quyền sửa

`COMPOSE_FILE` trong `.env` (sinh từ `.env.example`) ghép các file theo thứ tự. Chỉ sửa file của mình:

| File | Chủ | Nội dung |
|---|---|---|
| `compose.yml` | trưởng nhóm | tên project `vin-day28`, mạng, volume có tên. Cần mạng/volume mới: sửa file này trong PR của bạn, nhớ báo trưởng nhóm review |
| `compose.core.yml` | trưởng nhóm | minio, minio-init, qdrant |
| `compose.data.yml` | Data | postgres, kafka, connect, register-cdc, airflow, pipeline |
| `compose.gateway.yml` | Gateway/Tools | vllm-embedding, litellm, mcp-*, research-agent |
| `compose.agent.yml` | Agent | agent-api, sandbox-runner |
| `compose.observability.yml` | trưởng nhóm | prometheus, grafana, clickhouse, redis, langfuse-* |
| `compose.dev-lite.yml` | trưởng nhóm (mỗi người thêm phần hạ cấu hình của mình) | override cho máy yếu |

Lệnh `docker compose` chạy ở gốc repo tự đọc `.env`, nên không cần `-f`. Chạy `scripts/init-env` (issue #4) trước, hoặc tạm `cp .env.example .env` để chỉ kiểm cú pháp.

## Profile

Mỗi service **có đúng một nhóm profile** (kiểm bởi `scripts/check-compose`):

| Profile | Dùng cho |
|---|---|
| `core` | postgres, kafka, minio, minio-init, qdrant |
| `data` | connect, register-cdc, pipeline |
| `agents` | litellm, mcp-*, research-agent, agent-api, sandbox-runner |
| `observability` | prometheus, grafana |
| `full` | service **nặng**: airflow, airflow-scheduler, vllm-embedding, clickhouse, redis, langfuse-web, langfuse-worker. Chỉ nằm trong `full`, không kèm profile khác |
| `lite` | thay thế nhẹ, chỉ trong `compose.dev-lite.yml` (hiện có `tei-embedding`) |

- Bản đầy đủ (giảng viên, máy tích hợp): `COMPOSE_PROFILES=core,data,agents,observability,full`.
- Máy yếu (`compose.dev-lite.yml`): `COMPOSE_PROFILES=core,data,agents,observability,lite` và thêm `compose.dev-lite.yml` vào cuối `COMPOSE_FILE`. Khi đó không có Airflow, Langfuse, ClickHouse, vllm-embedding. Data gọi `curl /steps/...` của pipeline; `tei-embedding` mang alias mạng `vllm-embedding` nên LiteLLM không phải đổi cấu hình.
- Ở bản lite không có Langfuse: agent-api và litellm phải **chạy bình thường khi không có Langfuse** (bật trace theo biến môi trường, không lỗi khi thiếu). Gateway/Agent lưu ý.
- Một service một lần thoát mã 0 (minio-init, register-cdc) cũng cần profile; **không** dùng `docker compose up --wait` (treo), `scripts/wait-ready` lo việc chờ.

## Lệnh hằng ngày (Makefile)

| Lệnh | Việc |
|---|---|
| `make up` | `scripts/init-env` (sinh `.env`, kiểm `.llm.env`) → `scripts/check-compose` → `docker compose up -d` → `scripts/wait-ready`. Chạy lại không hỏng, không tạo lại dữ liệu |
| `make up-lite` | như trên cho máy yếu (`init-env --lite`) |
| `SKIP_LLM_CHECK=1 make up` | bỏ kiểm `.llm.env` khi chưa cần LiteLLM thật |
| `make status` / `make logs S=<service>` / `make stop` | xem trạng thái, log, dừng (giữ dữ liệu) |
| `make clean CONFIRM=1` | xóa container **và volume**; muốn thử lại từ máy trống |
| `make verify` | chạy lần lượt mọi file thực thi trong `scripts/verify.d/` (`NN-tên`). Mỗi người thêm script kiểm cho chặng của mình, thoát mã khác 0 nếu sai |
| `make models`, `make test` | gọi `scripts/download-models` (Gateway, #7) và `tests/run` (trưởng nhóm, #28); báo rõ nếu chưa có |

`scripts/wait-ready` chờ theo quy tắc: service có `restart: "no"` là **job** (phải thoát mã 0, mã khác là lỗi ngay); service có healthcheck phải healthy; service không có healthcheck chỉ cần đang chạy. Vì vậy mọi job một lần phải đặt `restart: "no"`.

## Image MinIO

MinIO đã ngừng đăng image chính thức: khi thử, token kéo ẩn danh cho `minio/minio` trên Docker Hub và `quay.io/minio/minio` đều bị từ chối. Nhóm dùng bản dựng từ mã nguồn MinIO của dự án Coolify, ghim `ghcr.io/coollabsio/minio:RELEASE.2025-10-15T17-29-55Z` (có sẵn `mc` và `bash`, không có `curl`/`grep`). Đây là image bên thứ ba: ghi vào báo cáo mục rủi ro. Đổi sang S3 khác chỉ cần giữ endpoint `minio:9000`, 3 bucket `lake`, `artifacts`, `langfuse` và biến `MINIO_ROOT_*`.

Docker Hub giới hạn 100 lượt kéo ẩn danh mỗi giờ theo IP: nếu `docker pull` báo 429, chạy `docker login` hoặc chờ hết giờ.

## Mẫu một service

```yaml
x-service-defaults: &service-defaults   # đã có sẵn ở đầu mỗi file compose.*.yml
  restart: unless-stopped
  security_opt: ["no-new-privileges:true"]
  logging: {driver: json-file, options: {max-size: "10m", max-file: "3"}}

services:
  mcp-data:
    <<: *service-defaults
    build: ./services/mcp-data               # hoặc image: <tên>:<tag ghim phiên bản>
    profiles: [agents]
    mem_limit: 384m
    environment:                              # chỉ các biến service cần (CONVENTIONS mục 2), KHÔNG env_file: .env
      JWT_SECRET: ${JWT_SECRET:?chạy scripts/init-env}
      APP_DB_PASSWORD: ${APP_DB_PASSWORD:?chạy scripts/init-env}
    ports:
      - "127.0.0.1:28112:28112"               # luôn có 127.0.0.1
    networks: [agents-net, core-net]
    depends_on:
      postgres: {condition: service_healthy}
    healthcheck:
      test: ["CMD-SHELL", "curl -fsS http://localhost:28112/health || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 6
      start_period: 15s
```

Quy tắc:

- Image **ghim phiên bản** theo [SERVICES](SERVICES.md). Image tự build: Dockerfile cùng thư mục service, chạy user không phải root nếu được.
- `mem_limit` bắt buộc (bảng dưới). `${VAR:?...}` để thiếu biến thì lỗi rõ ngay lúc `config`.
- Cổng publish dạng `127.0.0.1:<host>:<container>`. Service không cần truy cập từ host thì không publish.
- Healthcheck bằng `curl`/`wget` hoặc công cụ có sẵn trong image. Image không có curl/wget (MinIO, Qdrant): dùng `bash` với `/dev/tcp` như trong `compose.core.yml`. Không bỏ healthcheck: `scripts/wait-ready` coi service không có healthcheck là sẵn sàng ngay khi container chạy.
- Volume: dùng volume có tên đã khai báo trong `compose.yml`; không bind mount thư mục repo (ngoại lệ `./models` chỉ đọc).
- `docker compose` không đọc `.llm.env` trừ service litellm (`env_file: .llm.env`).

## Ngân sách RAM (máy tích hợp: WSL cấp 12 GiB)

`mem_limit` là **trần**, không phải mức giữ chỗ; tổng các trần vượt 12 GiB là bình thường. Đo thật sau 6 giờ chạy khoảng 9–10 GiB (SERVICES.md). Trần đề xuất, chủ service chỉnh nếu đo thực tế khác và ghi lý do vào báo cáo:

| Service | Trần | Ghi chú |
|---|---|---|
| vllm-embedding | 4 GiB | đo ~3,5 GiB trên CPU, service lớn nhất. Có thể dùng bản CUDA (`compose.gpu.yml`, làm sau khi Gateway xong #7) để đỡ ~3 GiB RAM host |
| clickhouse | 2 GiB | SERVICES gợi ý 3 GiB, hạ để vừa 12 GiB, kèm cấu hình bộ nhớ thấp `observability/clickhouse/`; đo lúc nhàn rỗi ~250 MiB |
| pipeline | 2 GiB | |
| litellm | 2 GiB | |
| airflow, airflow-scheduler | 1,2 GiB mỗi cái | SERVICES gợi ý 1,8 GiB, hạ để vừa 12 GiB; ghi vào báo cáo |
| langfuse-web / langfuse-worker | 2 GiB / 1 GiB | SERVICES gợi ý 3 / 1,5 GiB, hạ để vừa 12 GiB; đo ~870 / ~310 MiB lúc rảnh, web ~1,03 GiB khi thử tải 10 phút. Web đặt `NODE_OPTIONS=--max-old-space-size=1280`: với trần 1,5 GiB, Node tự giới hạn heap 864 MiB và chết "heap out of memory" sau vài phút có trace thật |
| kafka | 1,2 GiB | |
| connect | 1,3 GiB | |
| postgres, qdrant | 1 GiB mỗi cái | |
| minio | 0,8 GiB | |
| prometheus, grafana, agent-api | 0,5 GiB mỗi cái | |
| redis | 0,25 GiB | `maxmemory 200mb`, `noeviction` (Langfuse yêu cầu) |
| mcp-data, mcp-knowledge, mcp-actions, research-agent, sandbox-runner | 384 MiB mỗi cái | |

Máy tích hợp đóng Chrome/IDE nặng khi chạy đủ hệ: Windows chỉ còn ~3 GiB.

## Langfuse

Giao diện: http://127.0.0.1:28109, đăng nhập bằng `LANGFUSE_INIT_USER_EMAIL` / `LANGFUSE_INIT_USER_PASSWORD` trong `.env` (đăng ký mới bị tắt). Org, project `vin-day28` và cặp khóa `LANGFUSE_INIT_PROJECT_PUBLIC_KEY`/`SECRET_KEY` được tạo lúc khởi động, nên agent-api và LiteLLM dùng ngay khóa trong `.env`, địa chỉ nội bộ `http://langfuse-web:3000`. Sự kiện thô lưu ở bucket MinIO `langfuse`, dữ liệu trace ở ClickHouse. Cả cụm chỉ ở profile `full`; ở bản lite agent-api và LiteLLM phải chạy được khi không có Langfuse.

## Kiểm

`scripts/check-compose` (sẽ nằm trong `make verify`): `docker compose config` hợp lệ, mọi cổng bind `127.0.0.1`, mọi service có `mem_limit` và profile.
