# Kế hoạch Docker, Redis và triển khai AI

> Ngày khảo sát: 24/12/2026. Baseline code: `develop` tại `bdf1d689fffb2f463ef8d2a9cc641409609790e4`.
> Đây là kế hoạch triển khai và bằng chứng khảo sát, không xác nhận các thay đổi bên dưới đã được thực hiện. Phần VPS được bổ sung từ audit thực tế. Không chứa credential hoặc cấu hình môi trường đã render.

## 1. Tài liệu cần dùng và phạm vi trách nhiệm

| Nguồn | Dùng để quyết định |
| --- | --- |
| [PRODUCT_CONTEXT](PRODUCT_CONTEXT.md#5-ownership), [ROADMAP](ROADMAP.md) | Bình phụ trách infra, deployment, worker, review/deploy migration; giữ modular monolith |
| [ARCHITECTURE](ARCHITECTURE.md) | CoreAPI sở hữu auth, quyền, DB, business rules; một AI Service độc lập; frontend không gọi AI trực tiếp |
| [AI architecture](../ai/AI_architecture.md), [AI use cases](../ai/AI_USE_CASES.md) | Draft/Discussion và quota Redis là thiết kế; Bình làm infra/shared Redis client, Duy làm limiter/provider/chính sách |
| [AI Service README](../../ai-service/README.md), [runtime](../../ai-service/runtime.py), [main](../../ai-service/main.py) | Runtime thực tế, token, readiness theo capability, provisioning, benchmark đã báo cáo |
| [Compose chính](../../docker-compose.yml), [AI overlay](../../docker-compose.ai.yml), [egress overlay](../../docker-compose.ai-egress.yml) | Cách chạy local hiện tại và network isolation |
| [Backend config](../../backend/app/core/config.py), [AI client](../../backend/app/core/ai_client.py), [indexer](../../backend/scripts/index_embeddings.py) | Biến môi trường thật, HTTPS staging, fallback và job index |
| [Testing](TESTING.md), [CI](../../.github/workflows/ci.yml), [AI CI](../../.github/workflows/ai-service.yml), [migration runbook](../../backend/alembic/README.md) | Lệnh kiểm chứng, SQL Server và migration gate |

Một số tài liệu baseline còn nói AI Service/client chưa có trên develop và migration head là `20261119_02`. Code hiện có AI embedding/client/indexer và revision `20261222_04`. Khi triển khai phải kiểm tra revision thực tế bằng tooling; không lấy snapshot cũ làm deployment evidence. Không sửa contract API v1 để phù hợp kế hoạch infra.

Remote state kiểm tra ngày 24/12: [INF-01 #2](https://github.com/zaabinh/SE347-UITConnect/issues/2) và [AI-01 #7](https://github.com/zaabinh/SE347-UITConnect/issues/7) vẫn mở; PR #29/#30/#32 đã merge. [PR #36 realtime](https://github.com/zaabinh/SE347-UITConnect/pull/36), [PR #37 auth](https://github.com/zaabinh/SE347-UITConnect/pull/37) và [PR #38 AI draft](https://github.com/zaabinh/SE347-UITConnect/pull/38) đang mở. PR #36 có Redis Pub/Sub và thay đổi Compose; PR #37 có Redis auth rate limiter. Đây là các consumer cần phối hợp trước merge, chưa phải code của `develop`. PR #38 mới có draft runtime/FakeProvider; Gemini và public AI API chưa bàn giao. Không lấy bằng chứng test trong PR làm kết quả kiểm thử của lần audit này.

## 2. Hiện trạng code và khoảng trống

| Hạng mục | Đã có trong code | Còn thiếu / ảnh hưởng |
| --- | --- | --- |
| Core local | SQL Server, volume DB, healthcheck; `db-init` tạo DB local và chạy Alembic trước API; frontend; outbox profile | Chưa có cấu hình staging riêng; bind port DB/API/frontend ra mọi interface; default credential chỉ phù hợp local disposable |
| Image | Backend non-root + ODBC 18; frontend multi-stage non-root; AI non-root, dependency hashes | Chưa có quy trình phát hành image bất biến, manifest release và rollback; chưa chứng minh cả stack ở local/staging |
| AI embeddings | ONNX MiniLM, artifact revision/checksum, `/health`, `/ready`, token, giới hạn slot/time/rate, cache LRU in-process | Compose chưa giới hạn RAM/CPU, restart policy hoặc log rotation cho AI; chưa có target CPU/RAM evidence |
| Core AI | Lifecycle HTTP client, feature flags, semantic search/fallback, SQL embedding index | `AIServiceClient` bắt buộc HTTPS ở `APP_ENV=staging/production`; URL HTTP trong overlay chỉ dùng được development/test. Sai cấu hình làm client bị tắt với warning |
| Token wiring | AI đọc `ai-service/.env`; backend đọc `${AI_SERVICE_TOKEN}` từ Compose interpolation | Cần một nguồn secret mỗi môi trường, truyền rõ cho cả hai. Token chỉ ở `ai-service/.env` không tự cấp cho backend; token chỉ ở root env cũng chưa được overlay truyền rõ vào AI |
| Frontend config | Docker build truyền `NEXT_PUBLIC_API_URL`; Axios lấy origin và nối `/api/v1`; Next image allowlist cũng phụ thuộc origin | URL được nhúng lúc build; chỉ đổi env khi chạy container không đổi bundle. Staging phải build đúng public origin mà browser truy cập, không dùng hostname Docker/localhost trên máy người dùng |
| Embedding index | `python -m scripts.index_embeddings --interval N`, reconcile theo revision/content hash; remote inference ngoài DB session | Chưa có Compose process/schedule. Bật semantic search mà chưa backfill thì chưa có đầy đủ index |
| Generation | Có `runtime.generation`, auth/slot/rate/timeout riêng; readiness theo capability | Chưa có provider Gemini hay router Draft/Discussion. Bật `AI_GENERATION_ENABLED=true` không tạo ra chức năng |
| Redis | Compose service `redis` (dữ liệu tạm, không ghi đĩa), setting `REDIS_URL`, client dùng chung `backend/app/core/redis.py`, trạng thái tại `/health/dependencies` | Consumer hiện có: cache trending 60 giây. Chưa có ACL hoặc persistence. Không được coi dựng container Redis là đã hoàn thành quota |
| Outbox | Process độc lập dùng backend image, SQL outbox và retry/lease | Cần đưa vào staging release, cùng settings DB/provider và cơ chế quan sát backlog. Không thay bằng Redis queue |
| CI | Backend test/build/SQL migration/health smoke; frontend lint/typecheck/build/contract; AI test 3.12/3.13 và Compose parse | Chưa kiểm chứng full Compose stack, Redis ACL/persistence/quota hoặc image frontend trong integration stack; AI unit CI không dùng weights thật |

Nguồn: [Compose](../../docker-compose.yml), [Dockerfiles](../../backend/Dockerfile), [frontend image](../../frontend/Dockerfile), [AI image](../../ai-service/Dockerfile), [AI runtime](../../ai-service/main.py), [AI client](../../backend/app/core/ai_client.py), [AI flags](../../backend/app/core/config.py), [indexer](../../backend/scripts/index_embeddings.py), [migration mới](../../backend/alembic/versions/20261222_04_post_embeddings.py), [outbox](../../backend/scripts/outbox_worker.py), [AI proposal](../ai/AI_architecture.md).

## 3. Topology đích và giới hạn tài nguyên

Docker phải tái hiện được toàn bộ ứng dụng ở local và staging, đồng thời cho phép VPS chỉ chạy AI/Redis/worker nếu CoreAPI/frontend/SQL vẫn ở các dịch vụ hiện có. Không tự chuyển frontend, CoreAPI hoặc database khỏi Vercel/Render/SQL khi chưa kiểm tra deployment đang dùng và dung lượng VPS.

```mermaid
flowchart LR
  Browser --> Edge[HTTPS ingress]
  Edge --> Web[Next.js]
  Edge --> Core[CoreAPI]
  Core --> DB[(SQL Server)]
  Core --> AIProxy[HTTPS AI ingress]
  AIProxy --> AI[AI Service]
  Core --> Redis[(Redis quota)]
  Worker[Outbox worker] --> DB
  Indexer[Embedding indexer] --> DB
  Indexer --> AIProxy
  AI -. optional generation .-> Provider[Gemini]
```

- Network DB chỉ cho CoreAPI, migrator, outbox và indexer; AI/Redis/frontend không tham gia.
- AI private network chỉ cho AI và gateway/CoreAPI khi phù hợp. Giữ egress overlay riêng; embedding không cần Internet sau provisioning. Egress bridge hiện tại cho Internet nói chung, không phải allowlist Gemini.
- Redis network chỉ cho consumer/server đã xác định. Browser và AI embedding không cần Redis. Quota, auth rate limit và realtime relay dự kiến do CoreAPI sử dụng; không nối Redis vào AI chỉ vì cùng VPS. Tách ACL user và namespace cho từng consumer/môi trường.
- Local publish frontend/API vào loopback; DB port chỉ mở loopback khi native tooling cần. Staging chỉ ingress HTTPS công khai; Redis, SQL, API nội bộ và AI port không public. Nếu CoreAPI ở ngoài VPS, cần kết nối Redis có TLS, ACL và source restriction/private tunnel đã vận hành được, không mở plaintext 6379 ra Internet.
- AI chạy một process để tránh nhân bản model/RAM và giới hạn in-process. Khởi đầu benchmark ở 1 CPU, 1 GiB dành cho AI, concurrency 1, `ORT_THREADS=1`, chưa coi đây là SLO. Cộng RAM cho OS, Docker, Redis và workers trước khi quyết định colocation; full SQL Server local/staging cần ngân sách riêng.
- Theo [benchmark đã ghi](../../ai-service/README.md), workload batch tại 512 MiB đã OOM; 1 GiB hoàn thành trên máy thử. CPU VPS cần chạy model thật vì artifact tên AVX512-VNNI không đảm bảo mọi CPU tương thích.

Docker nối/ghi đè các overlay theo thứ tự và có thể hợp nhất danh sách ports; staging phải kiểm tra cấu hình cuối không còn port local ngoài ý muốn. Xem [Docker Compose merge](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/).

## 4. Kế hoạch sửa codebase theo đợt

### P0 — Chốt inventory và hợp đồng vận hành

Owner: Bình, phối hợp Duy/Chiều.

1. Ghi commit code đã chạy trên VPS, image IDs/digests, model revision/checksum, process đang chạy, giới hạn tài nguyên, cổng/network/volume và trạng thái TLS. Phân biệt image đã build với service đã healthy và CoreAPI đã kết nối được.
2. Chốt hai deployment modes: full stack Docker cho local/staging; VPS AI/Redis/worker dùng chung artifacts nếu app ở host khác. Chốt domain TLS, vị trí SQL và đường kết nối CoreAPI→AI/Redis; đây là gate trước thay firewall/DNS.
3. Thống nhất với Duy Redis key prefix theo môi trường, lệnh/ACL cần thiết, pool/timeouts/lifecycle, quota atomic và fail-closed; không tự mở rộng nghiệp vụ hoặc chuyển session/cache sang Redis trong đợt infra.

Phối hợp Đăng/Thiện với PR #36/#37: Pub/Sub và auth rate limit là phần tích hợp đã được đề xuất ở các PR đang mở; Bình cung cấp service/client contract, không viết lại hai nghiệp vụ. Chốt failure policy từng consumer: quota generation fail-closed; realtime dùng REST resync; auth phải có chính sách outage được Thiện/Bình duyệt, không tự áp dụng fallback in-memory làm giảm rate limit staging.

DoD: inventory đủ để tái tạo deployment, không có secret; không còn mơ hồ nơi chạy từng process hay owner. VPS findings nằm ở mục 5.

### P1 — Hoàn chỉnh Compose local và config

Owner: Bình; Chiều review AI client/indexer settings.

- Giữ `docker-compose.yml` là core local đang dùng; chỉnh các file hiện có trước. Bổ sung một staging overlay khi cần khác biệt thực tế, một env example cho Compose root không chứa secret, và Redis config/ACL template tối thiểu. Không tạo hai implementation ứng dụng hoặc deployment tool tự viết.
- Một nguồn token cho backend, indexer và AI; ưu tiên injection runtime rõ ràng. Khai báo settings backend đang cần mà Compose chưa chuyển: AI timeout/cooldown/semantic flags, public URL/OAuth khi bật, upload location. Tách provider secrets khỏi frontend và image/build args.
- Đồng bộ DB URL và mật khẩu SQL để đổi `MSSQL_SA_PASSWORD` không giữ URL cũ. Có ví dụ encoding URL hợp lệ, không tự in URL. Local có thể dùng tài khoản disposable; staging dùng runtime user và migrator user riêng.
- Redis local đã có trong Compose: không dùng profile, có healthcheck, giới hạn 64 MB và restart policy, chỉ mở ở loopback. Còn thiếu volume dữ liệu, auth/ACL và healthcheck dùng credential cho môi trường giữ quota. Redis không trở thành dependency bắt buộc của CoreAPI `/health` hoặc startup.
- Thêm indexer profile/service dùng backend image, `python -m scripts.index_embeddings --interval N`, cùng revision/token/URL/DB với CoreAPI, restart/backoff phù hợp; chạy sau migration. Không giả lập index bằng cron tải toàn corpus mỗi request.
- Thêm restart policy cho các process dài hạn, log rotation, graceful stop, volume legacy upload nếu ứng dụng còn dùng local media. Không mount source code vào staging image. Giữ AI model mount read-only hoặc image bundle, chọn một cách cho staging.
- Cấp model từ revision/checksum đã ghim trước startup; nếu bundle image thì giữ license/notice. Token/model thiếu phải báo lỗi rõ, core app vẫn chạy được khi bỏ AI profile.

DoD: clone sạch + hướng dẫn có thể chạy core; AI profile có readiness embeddings; Redis authenticated; indexer cập nhật index; restart giữ DB/upload/quota phù hợp chính sách. Chạy Windows PowerShell và Linux với cùng service definitions.

### P2 — Redis shared client và tích hợp quota

Owner: Bình làm service/shared client; Duy làm `UsageLimiter` và chính sách theo [AI architecture](../ai/AI_architecture.md#7-quota-và-chi-phí).

- Chỉ thêm một Redis client dependency đã được duyệt cho nhu cầu quota. Shared config dùng secret-safe representation, connect/command timeout hữu hạn, pool hữu hạn, đóng pool ở lifespan, lazy connection để Redis down không chặn core startup.
- Chốt ACL prefix và danh sách lệnh khi đã có limiter code. User runtime không có quyền admin, `FLUSHALL`, `CONFIG` hoặc truy cập key ngoài namespace của môi trường. Không dùng user mặc định quyền rộng để tiện healthcheck.
- Quota user và quota tổng phải consume atomic, key theo UTC day với TTL. Không dùng chuỗi `GET`/`INCR` rời rạc. Test cạnh tranh, TTL, boundary ngày, lỗi script và hết bộ nhớ. Duy sở hữu business semantics, Bình review vận hành.
- Với quota có tác động chi phí, đề xuất AOF `everysec`, durable volume, `noeviction` và headroom RAM cho rewrite; lỗi storage/quota phải fail-closed ở AI-only endpoint. AOF everysec vẫn có cửa sổ mất dữ liệu khi crash; không hứa quota bền tuyệt đối. Chốt mức mất quota có thể chấp nhận, backup/restore phù hợp.
- Một Redis instance ban đầu có thể dùng chung hạ tầng cho quota, auth rate limit và Pub/Sub sau review PR #36/#37; dùng namespace và ACL user riêng. Logical DB không thay thế isolation của Pub/Sub. Prefix channel hiện được PR #36 đề xuất là `uitconnect:realtime:v1`; cần thêm environment prefix trước khi dùng chung môi trường. Pub/Sub không có replay, notification SQL + REST resync vẫn là nguồn phục hồi. Không bật cache eviction trên instance giữ quota; chỉ tách instance khi có số đo hoặc yêu cầu isolation.
- Redis outage/timeout/OOM chỉ làm AI generation unavailable theo contract được duyệt; semantic embedding không phụ thuộc Redis và core CRUD vẫn phục vụ. Không dùng `FakeUsageLimiter` ở staging/production.

Nguồn vận hành: [Redis security](https://redis.io/docs/latest/management/security/), [Redis persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/) và [Pub/Sub delivery](https://redis.io/docs/latest/manual/pubsub/). ACL, firewall và TLS giải quyết các lớp khác nhau; authentication không mã hóa traffic.

DoD: test quota đồng thời không vượt giới hạn; Redis restart giữ state theo policy; outage không ảnh hưởng CoreAPI health/core CRUD; không có secret trong log/command output. Infra sẵn sàng không đồng nghĩa Draft/Discussion đã triển khai.

### P3 — Staging Compose, images và release gate

Owner: Bình.

- Staging overlay sử dụng `APP_ENV=staging`, image tags theo commit hoặc digest; yêu cầu secret thực và không kế thừa development credential. Vì config hiện chỉ enforce JWT strength ở production, staging cần validation/deploy check tương đương trước startup.
- Phân biệt staging full stack với VPS chỉ chạy dependencies: DB và bootstrap local phải được profile/override đúng, không bị kéo lên qua `depends_on` ở mode dùng external SQL. Migrator staging dùng DB đã cấp sẵn; local vẫn giữ luồng tạo DB disposable. Xác minh service graph sau merge overlay, không chỉ YAML parse.
- Frontend build với public API origin đúng môi trường; giữ tag frontend theo commit và môi trường nếu origin khác nhau. Kiểm tra CORS, OAuth redirect, `/api/v1`, legacy upload URLs và image origin từ browser thật. Không giả định runtime `NEXT_PUBLIC_API_URL` thay đổi được JS bundle đã build; không phát hành frontend build local sang staging nguyên trạng khi origin khác.
- `AI_SERVICE_URL` staging là HTTPS origin thật được client trust; gateway route đến AI private listener. Không đổi `APP_ENV=development`, tắt certificate verification hoặc nới validation chỉ để HTTP staging chạy.
- Dùng reverse proxy hiện có nếu đáp ứng TLS, giới hạn body/timeout và access-log redaction; chỉ thêm proxy mới nếu audit chứng minh chưa có. Chọn health liveness `/health` và readiness theo capability `/ready`; không gọi Gemini để probe.
- Tách migration thành release step `python -m scripts.migrate upgrade` với DB đã tạo và DDL user riêng; không dùng `setup_local_db`, seed demo hoặc tự migration trong API startup ở staging. Review expand revision `20261222_04`, test SQL Server trước deploy.
- CI build các image ứng dụng, kiểm tra các tổ hợp Compose bằng env giả và `config --quiet`; integration core SQL Server + frontend health; AI test offline, model smoke/benchmark ở job/handoff riêng; Redis ACL/persistence và quota test khi code tích hợp có mặt.
- Ghi release manifest gồm commit, image digest, migration revision và model revision; publish/deploy theo quyền đã cấp. CI green hoặc image build thành công không thay staging smoke.

DoD: staging full stack Docker hoạt động qua TLS; core chạy khi AI/Redis dừng; backfill và semantic search smoke bằng model thật; image rollback tái hiện được. Không bật generation trước provider/router/contract và evaluation gate của Duy.

### P4 — Vận hành server và bàn giao

Owner: Bình.

- Đồng bộ chỉ artifacts/config đã review từ repository, giữ server env/ACL ngoài Git với permission phù hợp. Trước khi thay đổi, ghi inventory và backup config/volume metadata cần cho rollback.
- Có restart sau boot (Docker/Compose + service manager đang dùng), log rotation, dung lượng disk/RAM/OOM/persistence checks, metadata request/latency/error không chứa prompt hoặc token. Worker theo dõi backlog/oldest event/retry/dead-letter từ SQL; indexer theo dõi last-success/deferred và revision.
- Chạy TLS expiry, backup/restore thử bằng dữ liệu giả/disposable, token rotation và rollback drill. Không đưa restart/reboot, firewall, migration hoặc gửi email thật vào một audit read-only.
- Bàn giao Duy endpoint AI HTTPS, service-token delivery qua kênh kín, Redis client contract và budget; bàn giao Chiều model revision, indexer lifecycle và smoke evidence.

DoD: có release/rollback/restore instructions tái hiện được, process tự phục hồi và giới hạn vận hành rõ. Không bổ sung Kubernetes, broker, vector DB hoặc hệ thống monitoring lớn cho scope này.

## 5. Audit VPS

Audit SSH ngày 24/12/2026, khoảng 15:43–15:48 UTC. Đăng nhập `deploy`, chạy lệnh đọc qua `sudo -n su - root`. Tên host thực tế là `vultr`; `ai-worker-redis` là vai trò của VPS do người dùng mô tả. Không suy ra nhãn provider đã được xác minh.

### Kết quả đã xác minh

| Thành phần | Bằng chứng trực tiếp | Kết luận |
| --- | --- | --- |
| Host | Ubuntu 24.04.5 LTS, x86_64, 1 vCPU Xeon Skylake, RAM 1.9 GiB, swap 5.3 GiB; filesystem 52 GiB, còn khoảng 38 GiB | Đủ để thử AI + worker + Redis với giới hạn và benchmark; chưa có bằng chứng cho full stack/SQL Server cùng máy. Swap không thay thế ngân sách RAM |
| Source | `/opt/uitconnect-vultr/repo`, detached HEAD sạch tại `bdf1d689fffb2f463ef8d2a9cc641409609790e4` | Trùng `develop` local sau pull; `prepare.sh` ghim commit, không tự cập nhật |
| Artifacts | `uitconnect-ai:bdf1d689fffb2f463ef8d2a9cc641409609790e4` (ID `2014734f6763`); `uitconnect-worker:<cùng commit>` (ID `bebb721474b8`) | Đã build hai image; chưa có image Redis được cache |
| Runtime | `docker ps -a` rỗng; không volume, không application network | Chưa deploy container. Sau container audit tạm, trạng thái vẫn rỗng |
| Docker | Engine 29.10.2, Compose 5.8.1; daemon đang chạy | Tooling sẵn có; không cần chạy lại `host.sh` |
| Bộ triển khai ngoài repo | `compose.yaml`, README, `prepare.sh`, `host.sh`, `tls.sh`, `http.conf.in`, `https.conf.in`, `check-db.py`, `smoke.py` | Đã chuẩn bị runbook/probes; chưa được quản lý cùng release trong repository |
| AI Compose trên host | Bundle model khi build; non-root, read-only, tmpfs, cap drop, restart/log rotation; 1 GiB RAM; publish `127.0.0.1:18080:8080` | Có nền tảng hữu ích để đưa về cấu hình deploy được review. Network AI hiện có outbound; chưa tương đương isolation/egress optional của repo |
| Worker Compose trên host | Profile `mail`, limit 384 MiB, grace 40s, worker env riêng | Chưa chạy, chưa đọc DB/claim event/gửi email |
| Redis Compose trên host | `redis:7.4-alpine`, `network_mode: none`, bind loopback trong container; maxmemory 64 MiB, limit 144 MiB; RDB/AOF tắt, không volume/ACL | Chỉ là placeholder độc lập, ứng dụng không thể kết nối. Không dùng cho quota hoặc realtime khi chưa sửa |
| Secrets | `secrets/ai.env`, `secrets/worker.env` mode 600; chứa cấu hình tách biệt. AI embedding bật, generation tắt | Token có giá trị nhưng chưa xác minh caller; `DATABASE_URL` worker còn marker placeholder. Các trường khác đã điền không chứng minh provider hợp lệ |
| TLS | Nginx đang chạy, chỉ site mặc định; `nginx -t` pass; chỉ listener 80, chưa 443; chưa có `uitconnect-ai.conf`/Let's Encrypt live certificate | TLS chưa cấu hình. `tls.sh` mới là công cụ chuẩn bị, chưa phải triển khai HTTPS |
| Firewall | UFW active, default deny incoming; cho 22/80/443 từ Anywhere cả IPv4/IPv6 | Chưa giới hạn SSH/HTTPS theo nguồn. Vultr cloud firewall, DNS, Render outbound ranges và Azure SQL firewall chưa được kiểm chứng |
| Vận hành | Docker/Nginx/Certbot timer có sẵn; chưa có custom UITConnect systemd unit; `/var/run/reboot-required` tồn tại | Cần lịch reboot bảo trì, restart/recovery và renewal drill; chưa reboot trong audit |
| SSH | Public key hiện có được thêm cho `deploy`; `.ssh` 700, `authorized_keys` 600; batch key login và sudo root pass | Đã sửa khả năng truy cập theo yêu cầu. Alias Windows `uit-connect` và `uitconnect` dùng chung config; có backup config cũ. Không đổi sshd hoặc tắt password login |

### Kiểm chứng image trên chính VPS

Chạy container tạm `--rm --network none --read-only`, 1 CPU/1 GiB RAM, cap drop, không mount secret hoặc gọi ứng dụng/database/provider. Dùng image hiện có; không build hoặc tải dependency/model mới.

- Checksum hai artifact bundle: **PASS**.
- Model load + warmup: **4.049 s**; một request synthetic: **16.219 ms**; peak process RSS: **475.0 MiB**.
- Vector: **384 chiều**, hữu hạn, L2 normalized: **PASS**. CPU đích chạy được artifact hiện tại dù tên artifact có AVX512-VNNI.
- `python -m unittest -q test_service` trong image, mount test file read-only: **16 tests, OK**.
- ONNX Runtime có warning không ghi được telemetry device ID trên filesystem read-only; inference vẫn pass. Cần kiểm tra lại cấu hình runtime trước release nếu muốn loại warning.

Đây là smoke một mẫu và unit tests offline trên image Python 3.12, không phải benchmark p95, HTTP readiness/auth, load test, cgroup peak memory hay chứng nhận staging. Chưa kiểm thử Python 3.13 trong lần này. Không còn container audit sau kiểm tra.

### Thứ tự hoàn thiện trên server

1. **Thu hồi drift vào repo:** dùng `compose.yaml` và TLS templates hiện có làm đầu vào; hợp nhất vào cấu hình staging/deploy được version control, tránh duy trì hai bộ cấu hình khác nhau. Giữ secrets ngoài Git. Bảo lưu checkout/image/config cũ cho rollback.
2. **Giữ topology đang được runbook dự kiến:** CoreAPI Render, frontend dịch vụ hiện có, SQL bên ngoài; VPS chỉ AI/outbox/Redis và indexer nếu đủ RAM. Đây là topology runbook, deployment ngoài VPS chưa được xác minh. Full stack staging Docker chạy trên host đủ RAM riêng hoặc dùng SQL staging bên ngoài; không đặt SQL Server lên VPS 2 GiB này theo mặc định.
3. **AI trước:** chạy bằng image đã kiểm; giữ 1 GiB, một inference slot, một ONNX thread. Thêm CPU budget/logging/restart phù hợp với host chỉ có 1 CPU. Kiểm tra `/health`, `/ready`, token sai/đúng, tải đồng thời, cgroup memory/OOM và CoreAPI fallback. Chưa bật flags bên CoreAPI.
4. **DNS/TLS:** chọn domain thật, xác minh A/AAAA, giữ Nginx host hiện có; review/chạy TLS script ở bước triển khai được cấp quyền. Cấu hình hiện chỉ proxy embedding và chặn public health theo chủ ý; generation sau này phải review route riêng. Kiểm tra renewal/dry-run, hạn certificate, TLS từ đúng caller Render; loopback smoke không chứng minh đường truyền bên ngoài.
5. **Redis usable:** thay `network_mode: none` bằng mạng consumer phù hợp, thêm ACL/volume/AOF/noeviction. Local/co-located dùng private network. Nếu CoreAPI tiếp tục ở Render, phương án đề xuất là native Redis TLS, `rediss`, tắt plaintext listener ngoài máy, chỉ cho nguồn outbound Render đã xác minh và IP quản trị cần thiết. Xác minh image hỗ trợ TLS; chốt mTLS hoặc server certificate + ACL rõ ràng. Không mở Redis cho Internet nói chung. Chưa mở port hoặc sửa firewall trong audit.
6. **Firewall/SSH:** đối chiếu UFW với Vultr firewall; giới hạn SSH theo IP/VPN quản trị và 443 theo caller phù hợp. Docker published ports có thể đi vòng qua UFW, nên cần cloud firewall và rule tương ứng với backend iptables/nftables đang dùng; kiểm tra reachability từ nguồn được phép/bị cấm. Giữ session SSH và kiểm chứng khóa trước khi siết access. Việc tắt root/password SSH là một bước hardening riêng sau khi đường quản trị đã được duyệt.
7. **Worker:** điền DB staging đúng môi trường; kiểm tra SQL TLS/firewall, migration revision và quyền tối thiểu. Đọc thống kê backlog trước khi chạy để tránh phát thư tồn đọng ngoài dự kiến; chỉ bật `mail` sau quyền gửi email thật rõ ràng. `RESEND_API_KEY` có giá trị không chứng minh được sender/key/quota hoạt động.
8. **Indexer và activation:** deploy process với cùng image/config/model revision, xác nhận migration `20261222_04` và backfill; đo RAM chung của AI/worker/Redis/indexer. Bật semantic flags lần lượt ở staging sau smoke từ CoreAPI thật; giữ generation tắt tới khi Duy bàn giao provider/public orchestration/quota và review đạt.
9. **Recovery:** thử container restart, boot recovery và backup/restore Redis trên fixture; lên lịch reboot host đang pending rồi xác nhận Nginx/TLS/Compose phục hồi. Không chạy migration, reboot, gửi email hay sửa cloud resources trong lần lập kế hoạch.

Tổng limit hiện tại 1 GiB AI + 384 MiB worker + 144 MiB Redis xấp xỉ 1.52 GiB, chưa tính OS/Nginx/Docker/indexer và peak/rewrite. Không chạy build đồng thời với inference trên máy này; theo dõi cả swap, disk và OOM trước khi chốt colocation. Limit CPU/RAM cuối là kết quả benchmark chung, không phải cộng các limit rồi kết luận đủ tải.

Nguồn quyết định mạng: [Redis TLS](https://redis.io/docs/latest/management/security/encryption/), [Docker firewall/UFW](https://docs.docker.com/engine/network/packet-filtering-firewalls/). Redis TLS cần image hỗ trợ và certificate verification; không thay bằng HTTPS reverse proxy thông thường cho giao thức RESP.

## 6. Ma trận nghiệm thu và lệnh kiểm chứng

Các lệnh trong bảng dưới là kế hoạch, trừ những kết quả đã ghi rõ ở mục 5 và đoạn sau bảng. Dùng env giả cho parse CI; không in `docker compose config`, full inspect/env hoặc secret URL vào log.

| Môi trường | Kiểm chứng | Đạt khi |
| --- | --- | --- |
| Static local/CI | `docker compose config --quiet`; thêm `-f docker-compose.ai.yml --profile ai`; thêm overlay egress cuối | Parse thành công, kiểm tra riêng mạng/port cuối không có exposure ngoài dự kiến |
| Core local | `docker compose up -d --build`; `docker compose ps`; HTTP `/health`; frontend browser smoke | DB healthy, migrator exit 0, API và web hoạt động; AI/Redis không cần bật |
| AI local | Provision model; AI overlay/profile; probe `/ready` trong network private; authenticated embedding | Embeddings ready, vector hợp revision/dimension; sai token trả 401; AI không có DB/public port |
| AI unit | Lệnh offline Docker trong [AI README](../../ai-service/README.md#build-test-và-benchmark) | Python 3.12/3.13 tests pass, không dùng provider/network/model thật |
| Core AI tests | `python -m pytest -q tests/test_semantic_search.py tests/test_hybrid_feed.py tests/test_feed_upload_api.py` từ backend | Fallback, visibility, index lifecycle và feed regressions pass |
| Migrations | `python -m scripts.verify_migrations` trên SQL Server disposable, theo [CI](../../.github/workflows/ci.yml) | Upgrade/compatibility/policy checks pass, không thay DB thật |
| Redis | Probe auth/ACL, TTL, concurrent quota, restart, storage failure bằng disposable data | Unauthorized bị từ chối; quota atomic; persistence đúng policy; core vẫn healthy khi Redis down |
| Staging | TLS/auth/CRUD, indexer, search; AI timeout/429/down/restart; token rotate; resource benchmark | Ghi rõ commit/image/model/revision, không OOM, fallback đúng và rollback đã thử |

Service Redis local đã có; indexer và staging overlay trong kế hoạch chưa tồn tại; không copy lệnh giả định tên đó trước khi implementation hoàn tất. Staging smoke email/provider thật chỉ thực hiện khi được cấp quyền và fixture phù hợp.

**Đã chạy ở local:** cả ba tổ hợp `docker compose -f docker-compose.yml [AI overlay] [egress overlay] [--profile ai] config --quiet` đều exit 0. Docker CLI có warning không đọc được user config trong sandbox; không ảnh hưởng parse. Docker Desktop Linux daemon chưa chạy nên chưa `up/build` full local stack. **Đã chạy ở VPS:** Git status/HEAD, OS/resources/listeners, Docker inventory, Compose services/profiles, `nginx -t`, unit/service inventory, env completeness chỉ xuất trạng thái, model smoke và 16 unit tests như mục 5. Chưa chạy full backend/frontend tests, SQL migration/integration, Redis runtime, HTTP AI end-to-end hay staging smoke vì đây là audit/kế hoạch và các service chưa được triển khai.

## 7. Rollback và các quyết định còn mở

1. Tắt feature flags ở CoreAPI trước khi dừng/đổi AI; semantic search trở lại lexical baseline. Generation giữ tắt khi chưa có code/contract.
2. Đưa API/workers về image digest trước; giữ schema expand và Redis volume. Không downgrade/drop `post_embeddings` hay chạy `down -v` để rollback ứng dụng.
3. Model đổi revision cần reindex; không trộn vector revision. Lưu artifact đã kiểm checksum để rollback cùng index policy.
4. Trước khi thu hồi token/key cũ, xác minh session/consumer mới đã hoạt động; không khóa đường quản trị duy nhất.

Cần chốt sau audit: nơi chạy CoreAPI/frontend/SQL; ngân sách RAM thực của VPS; domain/TLS và Redis transport khi consumer ngoài máy; persistence/backup quota; outbox và indexer chạy ở đâu; thời điểm bàn giao limiter/provider từ Duy. Những lựa chọn này chưa phải cấu hình đã triển khai.

Thứ tự PR đề xuất vào `develop`: (1) Compose local/config/indexer và Redis service; (2) shared Redis client + phối hợp ACL/consumer với PR #36/#37 và quota của Duy; (3) staging overlay/TLS/release/CI/runbook dựa trên cấu hình server hiện có; (4) áp dụng staging và ghi evidence activation/rollback. Không tạo issue, push, PR hoặc merge trong lần lập kế hoạch. File kế hoạch này là tài liệu mới duy nhất, cần để lưu audit VPS và giao việc triển khai; không tạo API contract hoặc runbook cạnh tranh.
