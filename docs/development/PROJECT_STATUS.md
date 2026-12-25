# UITConnect V2 — Project Status

> Snapshot kiểm tra GitHub: 2026-12-07 (Asia/Ho_Chi_Minh). Không phải trạng thái realtime; cần refresh trước khi review PR hoặc điều chỉnh roadmap.
> Đọc [PRODUCT_CONTEXT.md](PRODUCT_CONTEXT.md) và [ROADMAP.md](ROADMAP.md) để hiểu mục tiêu và dependencies. [ARCHITECTURE.md](ARCHITECTURE.md) cung cấp bản đồ kỹ thuật; [TESTING.md](TESTING.md) là quy trình, không phải kết quả test.

## 1. Executive status

**Giai đoạn:** V2 foundation / integration preparation. Repository đã có forum core, modular backend, transaction patterns, Alembic baseline và deployment configuration. API v1 candidate và R2 primitives tồn tại trên nhánh riêng, chưa merge vào `develop` trong snapshot kiểm tra. Không có bằng chứng đủ để xác nhận production-ready hay hoàn thành sprint.

- 9 GitHub issues mở; không có issue đóng trong kết quả liệt kê toàn bộ issues.
- GitHub pulls endpoint với `state=all` trả danh sách rỗng tại thời điểm kiểm tra. Không suy ra chưa có review ngoài GitHub hoặc chưa có code local.
- `develop` HEAD: `12fafeaccdf74ca82111d201dc7acc4eb19ee5be` (25/11/2026, README refresh).
- Chưa thực thi CI, test suite, migration hay staging smoke trong lần lập snapshot. Các kết quả test được báo cáo trong tài liệu được ghi rõ nguồn.
- Không đặt tỷ lệ hoàn thành tổng thể vì issue checkboxes, branch code và E2E acceptance chưa đồng nhất.

## 2. Branch inventory

| Branch | HEAD | Commit cuối (UTC date) | Ý nghĩa |
|---|---|---|---|
| [`develop`](https://github.com/zaabinh/SE347-UITConnect/tree/12fafeaccdf74ca82111d201dc7acc4eb19ee5be) | `12fafea` | 2026-11-25 | Nhánh tích hợp mặc định; nguồn xác định baseline merged |
| [`refactor/api-standard`](https://github.com/zaabinh/SE347-UITConnect/tree/a28fd49147f4012d03438c1fa33262261425cff1) | `a28fd49` | 2026-11-21 | REST v1 candidate, API contract, FE inventory/tests |
| [`feature/cloudflare-r2-media-upload`](https://github.com/zaabinh/SE347-UITConnect/tree/7998ab1cb6d53a46da6472375533009909328e17) | `7998ab1` | 2026-11-22 | MD-01 reviewed design + media primitives, draft migration |
| [`feature/auth-user-management`](https://github.com/zaabinh/SE347-UITConnect/tree/feature/auth-user-management) | `12fafea` | 2026-11-25 | Cùng HEAD với develop; chưa thấy commit riêng tại snapshot |
| [`NhatAnh`](https://github.com/zaabinh/SE347-UITConnect/tree/b7f56e721aa54adde1a3d229a6b0a7233757768f) | `b7f56e7` | 2026-11-22 | Smart-tag frontend prototype, admin post view theo commit title |
| [`master`](https://github.com/zaabinh/SE347-UITConnect/tree/6b638b5b1317b2d95c8778cba517d7015a4225c8) | `6b638b5` | 2026-09-23 | Nhánh cũ; không dùng làm baseline integration mới |

Các branch snapshot chỉ là remote state; code local chưa push không thể kiểm chứng.

## 3. Trạng thái issue

Quy ước: **Baseline** = có trên develop; **Branch** = code/tài liệu trên nhánh riêng; **Pending** = chưa có bằng chứng đủ; **Accepted** chỉ khi DoD/review/merge/verification phù hợp. GitHub Open/Closed là trạng thái tracking, không tự suy ra hoàn thành nghiệp vụ.

| Issue | Owner | GitHub | Tiến độ có bằng chứng | Next action / blocker |
|---|---|---|---|---|
| [#1 API-01](https://github.com/zaabinh/SE347-UITConnect/issues/1) | Bình | Open | Branch: scope checkboxes đã tick; `API_CONTRACT.md`, v1 code, snapshots/inventory/compatibility tests trên `a28fd49` | Review diff, test contract/FE, thống nhất baseline và merge; develop vẫn dùng legacy routes |
| [#2 INF-01](https://github.com/zaabinh/SE347-UITConnect/issues/2) | Bình | Open | Baseline: outbox worker + retry/lease/idempotency có sẵn; scope hardening chưa tick | Audit concurrency/failures, thống nhất enqueue contract, triển khai worker và smoke |
| [#3 FE-01](https://github.com/zaabinh/SE347-UITConnect/issues/3) | Na | Open | Pending full refactor; `NhatAnh` có feature smart-tags riêng, không chứng minh hoàn thành feature architecture | Audit migration boundaries, API v1 integration và FE build/regression |
| [#4 FE-03](https://github.com/zaabinh/SE347-UITConnect/issues/4) | Na | Open | Pending cleanup toàn diện; settings placeholder và randomized tag logic còn trên develop | Hoàn thành UI/API matrix, kiểm tra mounted components, ẩn unsupported actions |
| [#5 MD-01](https://github.com/zaabinh/SE347-UITConnect/issues/5) | Đông (Bình phối hợp) | Open | Design approved with changes 22/11; Branch: adapter/policy/verification/models, draft migration và offline tests | Chốt API baseline/schema, resources, lifecycle integration, real R2 config, SQL Server migration, frontend và smoke |
| [#6 AU-01](https://github.com/zaabinh/SE347-UITConnect/issues/6) | Thiện | Open | Baseline: plain-text Resend adapter + reset outbox; chưa có bằng chứng hoàn tất AU-01; auth branch cùng HEAD develop | HTML/text contract với Đăng, provider errors, mocked tests; Bình cấu hình secret/sender |
| [#7 AI-01](https://github.com/zaabinh/SE347-UITConnect/issues/7) | Duy | Open | Pending: chưa tìm thấy nhánh/tài liệu AI architecture trong branch inventory kiểm tra | Chốt use cases, module boundaries, permission-aware retrieval và API proposal |
| [#8 NT-01](https://github.com/zaabinh/SE347-UITConnect/issues/8) | Đăng | Open | Baseline: persisted notifications; chưa tìm thấy deliverable trigger matrix/realtime design trong inventory | Matrix, template/channel contract với Thiện, preference/realtime design |
| [#9 TG-01](https://github.com/zaabinh/SE347-UITConnect/issues/9) | Chiều + Na | Open | Branch: `NhatAnh` smart-tags feature và Next route; fallback lexical/deterministic có code, upstream optional | Verify semantic backend/model + interests, contract v1 compatibility, tag navigation/filter/hashtag UX, evaluation/build |

Assignees đã xác minh từ GitHub issue listing. Đông dùng đúng username `QuangDong-2006`. AU-03 đã có issue [#13](https://github.com/zaabinh/SE347-UITConnect/issues/13) (tạo 15/12/2026, gán Thiện). Các issue trong backlog AU-02, FD-01/02/03, FE-02, MD-02, ST-01/02, NT-02, AI-02 chưa được tìm thấy trong listing; không gắn GitHub number giả.

## 4. Baseline functionality trên develop

| Domain | Hiện trạng có bằng chứng | Gap / lưu ý |
|---|---|---|
| Auth | Register/login/logout, JWT access/refresh, me, complete-profile, Google OAuth routes, password reset code | Register `is_verified=True`; verification/resend còn stub. Refresh rotation, token transport/OAuth, rate limiting, password policy cần hardening; live email chưa xác minh |
| Posts/social | Models, routers/services cho create/edit/delete/share, likes/bookmarks, comments/reply, follow, reports/moderation | Cover lưu chuỗi `cover_image`; share đang copy nội dung/cover bài gốc; cần review visibility. Không khẳng định toàn bộ E2E đã chạy |
| Feed/search | Feed/recommendation routes, tags và search có code | Ranking, pagination correctness, performance và recommendation quality chưa đánh giá trong snapshot |
| Frontend | Next.js routes auth, feed, post, create/edit, profile, dashboard, settings | Settings page chỉ có layout + text; editor tag suggestion có `Math.random()` và interests, không phải semantic. Audit cũ thấy mock store/demo/inert actions; Na phải xác minh từng mounted consumer mới nhất |
| Media | Local upload route, `/uploads` mount và cover string | R2 chưa tích hợp vào develop; legacy file/Data URL migration cần xử lý |
| Notification | Persisted notifications, REST | Realtime/WebSocket, preferences, HTML email architecture chưa chứng minh đã hoàn thành |
| DB | SQL Server + Alembic; baseline verification report | Feature migrations cần review; backup/restore exercise bị skip theo report |
| Infra | Docker Compose với DB init/API/FE và optional outbox worker; GitHub Actions; Render blueprint | `render.yaml` tại develop chỉ cấu hình free web service, chưa chứng minh worker/cleanup/production deployment hoạt động. Secrets/CORS/staging phải xác minh |

### API baseline vs candidate

`develop/backend/app/factory.py` đăng ký các router với prefix legacy như `/auth` và `/api`; chưa áp dụng `/api/v1` thống nhất. `docs/API_ENDPOINTS.md` (overview partial) đã bị xóa trong PR #12; `docs/API_CONTRACT.md` là nguồn duy nhất.

`refactor/api-standard` có `docs/API_CONTRACT.md` (3428 dòng tại lần đọc), frontend inventory, compatibility tests và v1 contract fixtures. Generated OpenAPI là nguồn machine-readable từ code; không tạo specification viết tay cạnh tranh. Candidate vẫn phải review/merge, không tự coi deployed.

### Database baseline evidence

[BASELINE_VERIFICATION.md tại develop](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/backend/alembic/BASELINE_VERIFICATION.md) báo cáo ngày 19/11: 16 application tables, 46 indexes, 31 FKs; replay/stamp/drift checks và migration lock/expand-contract exercise. Source adoption chỉ thêm Alembic version metadata; báo cáo ghi backup/restore skipped và future feature migrations chưa áp dụng. Đây là historical report, không phải live DB inspection ngày 07/12.

## 5. MD-01 detailed handoff

Nguồn: [design tại `7998ab1`](https://github.com/zaabinh/SE347-UITConnect/blob/7998ab1cb6d53a46da6472375533009909328e17/docs/MEDIA_R2_DESIGN_vi.md), [review comment](https://github.com/zaabinh/SE347-UITConnect/issues/5#issuecomment-7072868351).

| Decision | Review / implementation evidence |
|---|---|
| Storage | 2 private + 1 public assets per env: design approved; provisioning chưa xác minh |
| Validation | JPEG/PNG, 5 MiB, 4096/chiều, 8M pixels; tăng 16M chỉ sau benchmark Render |
| Verification | Bounded decode/re-encode primitive có code; hard timeout/RAM isolation/concurrency controls và end-to-end integration chưa có |
| Upload abuse | TTL 300s; quota/day limits và giám sát cần thực hiện; không có hard byte ingress guarantee |
| Read access | 60s restricted/300s active theo review; policy primitive có code, frontend refresh và live signed GET chưa kiểm chứng |
| API | 4 endpoints proposed; application/router chưa tích hợp |
| Post | `cover_media_id` và share policy draft; full shared-post visibility và FE integration cần nghiệm thu |
| Retention | Orphan 24h, deleted 7d, temporary expiry buffer + lease; cleanup CLI chưa có |
| Migration | Draft revision `20261122_03` nối `20261119_02`, expand-only theo design; chưa chạy SQL Server thật. Đông viết/review với Bình; Bình deploy |
| Infra | Render Cron Job đề xuất, chưa xác minh cấu hình; Bình giữ Cloudflare/secrets |
| Logo | HTTPS public asset + `MAIL_LOGO_URL`; chưa có evidence URL thật |

Bản design báo cáo local suite ngày 22/11: **193 passed, 19 warnings, 35.03s**, gồm 34 media tests mới (offline SDK/policy/verification/SQLite/DDL). Benchmark local Windows 11 concurrency 1 có ghi trong design; không dùng làm benchmark Render. Kết quả này do tài liệu báo cáo, không được chạy lại tại snapshot.

Bình cần bàn giao R2 endpoint/account ID, tên private buckets và credentials development giới hạn bucket qua kênh bí mật; staging runtime và production tokens riêng. Không ghi giá trị secret hoặc signed URL thật vào tài liệu.

## 6. Blockers / next decisions

| Priority | Action | Owner |
|---|---|---|
| P0 | Xác nhận API-01 candidate, xử lý compatibility và merge sequence; review các branch theo base thực tế | Bình + Na + domain owners |
| P0 | Chốt Media schema/Alembic head, cung cấp R2 env dev/staging, benchmark Render; tích hợp application/router | Bình + Đông |
| P0 | Chốt EmailMessage/Template/Outbox contracts; cấp Resend credentials an toàn; verification/reset template trước | Bình + Thiện + Đăng |
| P0 | Kích hoạt verification thật, password policy, rate limits, access/refresh security và redirects FE | Thiện + Na |
| P0 | Xác định FE-01/03 deliverable, dọn active mock, không ẩn UI thuần client | Na |
| P0 | Tạo FD-01 khi lead yêu cầu, thiết lập correctness baseline; kiểm tra TG-01 backend progress | Chiều + Bình |
| P1 | Review `NhatAnh` smart-tags route: upstream path whitelist legacy `/api/posts/...`, candidate TG-01 `/api/v1/tags/suggestions`; xác nhận interests/model thật, tránh 2 API contracts | Na + Chiều + Bình |
| P1 | Nhận notification/AI design artifacts; chốt realtime/AI use case scope và dependencies | Đăng + Duy + Bình |
| P0/P1 | Cập nhật actual deployment/CI/test evidence, migration/backup plan, release date sau integration | Bình + nhóm |

## 7. Documentation audit / handoff

Kiểm tra lại các cây Git tại đúng HEAD trong bảng branch inventory ngày 07/12/2026. `develop` vẫn chưa có các tài liệu context dưới đây; `AGENTS.MD` chỉ có trên nhánh API. Kết quả listing issues/pulls vẫn là 9 issues open, 0 PR tìm thấy. Không có bằng chứng thay đổi tiến độ kể từ snapshot trước.

| Tài liệu | Trạng thái repository | Hướng xử lý |
|---|---|---|
| `README.md`, `docs/BACKEND_TRANSACTIONS.md` | Có trên develop | Giữ; không nhân bản hướng dẫn setup/transaction |
| `Database/database.md`, Alembic README / BASELINE_VERIFICATION | Có trên develop | Giữ, cập nhật khi schema đổi |
| `docs/API_ENDPOINTS.md` | Đã xóa trong PR #12 | Không dùng; tham chiếu `docs/API_CONTRACT.md` |
| `docs/API_CONTRACT.md` | Nguồn duy nhất cho REST API (sinh từ OpenAPI) | Cập nhật qua renderer; không viết thêm spec cạnh tranh. Baseline OpenAPI `approved-v1` đã duyệt 15/12/2026 |
| `AGENTS.MD` | Có trên refactor/api-standard | Nâng cấp thành root `AGENTS.md`, kế thừa quy tắc tối giản file/script, Graphify/Ponytail nếu có; không giữ hai tên chỉ khác case |
| `docs/MEDIA_R2_DESIGN_vi.md` | Có trên feature/cloudflare-r2-media-upload | Giữ thiết kế chuyên biệt; cập nhật theo MD-01 |
| `graphify-out/GRAPH_REPORT.md` | Có trên develop | Dùng hỗ trợ tìm code, kiểm tra độ mới trước khi tin |
| `HUONG_DAN_CHAY_LOCAL_NA.md`, `NA_IMPLEMENTATION_NOTES.md` | Có trên NhatAnh | Branch handoff; chỉ nhập phần còn đúng sau review integration |
| `PRODUCT_CONTEXT.md`, `ROADMAP.md`, `PROJECT_STATUS.md` | Chưa có trên develop | Bộ context cập nhật bàn giao ngoài repo |
| `ARCHITECTURE.md`, `TESTING.md` | Chưa có tài liệu chuyên biệt trên develop | Tài liệu mới bàn giao ngoài repo; phân biệt baseline và target |

Bộ tài liệu bàn giao gồm 6 file, chưa commit/push. `AGENTS.md` đặt ở root, 5 file còn lại ở `docs/`. Không tính việc tạo file bàn giao này là tiến độ implementation hoặc milestone đã được nghiệm thu.

## 8. Evidence links and refresh protocol

- [GitHub issues](https://github.com/zaabinh/SE347-UITConnect/issues) · [Pull requests](https://github.com/zaabinh/SE347-UITConnect/pulls) · [Branches](https://github.com/zaabinh/SE347-UITConnect/branches)
- [README at develop snapshot](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/README.md) · [Backend transactions](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/docs/BACKEND_TRANSACTIONS.md) · [Render config](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/render.yaml)
- [API candidate](https://github.com/zaabinh/SE347-UITConnect/blob/a28fd49147f4012d03438c1fa33262261425cff1/docs/API_CONTRACT.md) · [Media design](https://github.com/zaabinh/SE347-UITConnect/blob/7998ab1cb6d53a46da6472375533009909328e17/docs/MEDIA_R2_DESIGN_vi.md)
- [Smart-tags Next API prototype](https://github.com/zaabinh/SE347-UITConnect/blob/b7f56e721aa54adde1a3d229a6b0a7233757768f/frontend/app/api/fe/tag-suggestions/route.ts)

Khi cập nhật file này: kiểm tra remote HEAD và branch, đọc issue/PR/CI evidence, phân biệt code merged với branch-only, ghi test nào thực chạy và môi trường nào, cập nhật blockers và next actions. Không suy ra deploy thành công từ config hoặc closed issue. Nếu có công việc chỉ nằm local hay ngoài GitHub, ghi nguồn và mức xác nhận riêng. Không thêm progress tracking script chỉ để cập nhật Markdown.

## 9. Local API / deployment audit — 2026-12-07

Phạm vi lần kiểm tra này là **working tree `refactor/api-standard` tại `a28fd49147f4012d03438c1fa33262261425cff1`**, không phải một lần merge/deploy `develop`. Giữ nguyên thay đổi có sẵn ở `AGENTS.MD` và bộ context `docs/development/`; chỉ bổ sung section này vào snapshot. Tài liệu context hiện nằm trong `docs/development/`, khác các link `docs/*.md` trong root agent instructions; không tạo thêm bản sao cạnh tranh. GitHub connector xác nhận 9 issues mở và pull-request search trên repository trả rỗng; không sửa remote, issues hoặc baseline approval.

### Kiến trúc và contract thực tế

- Factory/central v1 router, registered routes, DTO, auth/ownership, application/domain/repository và consumer inventory khớp **62 REST operations**: 60 nghiệp vụ + root/health. `check_api_contract --check-docs` pass; candidate provenance tái sinh đúng từ source commit; oasdiff candidate/current không có thay đổi. Không sửa request/response/status/auth policy, không regenerate approved baseline, không tạo spec mới.
- Modular Monolith/UoW/outbox được giữ: write use case điều phối transaction, repository không tự commit theo architecture tests; email được enqueue cùng transaction rồi giao bởi worker. Feed vẫn import các query/pagination helpers nội bộ từ Posts repository (`backend/app/modules/feed/repository.py:10`): boundary còn coupling, không phải mọi module đã có public interface độc lập. Không refactor chéo module trong audit này.
- Graph backend đã cập nhật: **1320 nodes, 4319 edges, 60 communities**; frontend, product docs, Docker/Render/CI được đọc trực tiếp vì nằm ngoài phạm vi structural graph backend. Graph không thay cho runtime evidence. Có 13 self-loop edges, thiếu SQL parser cho 3 file, 7 file unsupported và 4 file không có symbols; không phát hiện dangling/missing endpoints trong post-build graph. Incremental update giữ 9 nodes từ 2 file còn trên disk nhưng ngoài tập AST scan theo fail-closed policy; một số community labels giữ lại/đổi theo hub, chưa semantic review. Token extraction cost: 0 input / 0 output (AST/heuristics, không semantic LLM). Xem `graphify-out/GRAPH_REPORT.md`.

### Phân loại API ở nhánh candidate

| Operation / nhóm | Trạng thái và bằng chứng | Phần chưa hoàn thiện |
| --- | --- | --- |
| 56 operations được Newman gửi, bao gồm 2 system | **Verified trong HTTP/SQLite fixture**, assertions theo DTO/status/error/permissions; không đồng nghĩa verified SQL Server/staging | Media và collaborative giữ nhãn Partial về nghiệp vụ dù contract HTTP pass |
| `auth_verify_email`, `auth_resend_verification` | **Disabled**; router trả thông báo tắt, register đặt `is_verified=True` | AU-01 chốt activation/security policy; không coi 200 của stub là email được xác minh |
| `auth_google_login`, `auth_google_callback` | **Implemented**, provider E2E **chưa Verified**; backend tests dùng mocks | Review state/PKCE, provider failures/timeouts và token transport; callback đang đưa access/refresh token vào query URL |
| `auth_forgot_password`, `auth_reset_password` | **Implemented**; local/backend outbox/reset tests pass, delivery **Partial / chưa Verified với provider** | Worker riêng, sender/provider config, real delivery, HTML/text và monitoring theo AU-01/INF-01 |
| `media_upload_image` | **Partial**: filesystem JPEG/PNG, magic signature + 5 MiB cap; HTTP upload Verified | Không phải R2; public static URL, chưa có private object lifecycle/ownership/re-encode như MD-01 |
| `recommendations_list_collaborative` | **Partial** về `similar_user_count` luôn 0, đã được contract mô tả đúng; HTTP schema Verified | Chưa có số thống kê thật; không sửa score/ranking/semantics trong audit |
| Settings, semantic tag suggestion backend, AI assistant/draft, WebSocket/preferences | **Planned / chưa có REST operations tương ứng** ở nhánh đang kiểm tra; settings page là placeholder | Không tạo request giả hoặc triển khai roadmap trong collection |
| Legacy endpoints trên `develop` | Khác v1 candidate; chỉ là migration context, không tự gắn nhãn đã retire trên deployment | Phải thống nhất API-01, frontend, auth/media branches trước integration |

Danh mục operation, DTO, parameters, sorting/pagination và consumer đầy đủ giữ tại `docs/API_CONTRACT.md`, generated OpenAPI và `backend/tests/frontend_api_inventory.json`. Collection bao phủ đủ 62 operations theo domain; không thêm contract song song. Không thấy discrepancy mới giữa contract facts và implementation cần đổi API trong phạm vi này. Các gap về security/feature completeness dưới đây được giữ riêng với việc contract khớp code.

### Findings và quyết định còn mở

| Mức độ | Evidence / impact | Hướng xử lý và owner |
| --- | --- | --- |
| **Major — security/policy** | `posts/domain.py:69` sao chép content/cover khi share; đọc share chỉ kiểm tra trạng thái share. Local reproduction qua routers: share được approve, admin resolve report `hide_post` trên nguồn → người share nhận **403 ở nguồn nhưng 200 ở share, vẫn có copied source text**. Dữ liệu đã ẩn có thể tiếp tục được đọc qua bản sao | Bình + Posts/Moderation chốt có propagate source visibility, redact snapshot hay cho phép snapshot độc lập. Nếu yêu cầu propagate visibility thì đây là release blocker. Không tự đổi semantics/contract khi chưa có quyết định |
| **Major — security/deployment** | `factory.py` mount `/uploads` công khai; `media/application.py` không decode/re-encode ảnh; `render.yaml` free web service dùng local `UPLOAD_DIR`, Compose chỉ có DB volume | Bình + Đông hoàn tất MD-01/private media, migration/consumer integration và storage persistence trước phát hành có private media; không thêm disk/provider/config từ xa trong audit |
| **Major — auth** | `auth/google_oauth_service.py` không có state/PKCE trong authorization request; `auth/application.py` đưa token vào callback query, FE đọc từ URL. Refresh trả lại refresh token cũ; logout không thu hồi access JWT đã phát. Chưa có application rate limiter | Thiện + Bình review OAuth/token lifecycle/password/rate-limit theo AU scope; không kích hoạt hoặc thay policy bằng collection |
| **Blocker — release evidence** | Nhánh chỉ có `candidate-v1` với approval null; compatibility CI cần externally trusted approved snapshot commit. Không có bằng chứng cấu hình gate đã được chốt hoặc v1 đã merge/deploy | Bình/owners review và phê duyệt candidate riêng, cấu hình trusted baseline qua quy trình được phép; không tự bless candidate để CI xanh |
| **Major — operations** | Render Blueprint chỉ có API web service; worker riêng không được provision bởi file này. `/health` chỉ liveness. Alembic head trong source là `20261119_02`; không đọc được trạng thái SQL Server runtime vì Docker daemon không chạy | Bình xác minh SQL Server migrations/locks, worker cùng DB/config, retries/failed-event monitoring, readiness/smoke và backup/restore trong môi trường được cấp quyền |
| **Major — remaining product work** | Settings placeholder, verification disabled, realtime/preferences/AI/semantic backend chưa có ở nhánh này; FE vẫn dùng cấu trúc `app/components/lib` | Theo ownership FE-01/03, AU-01, MD-01, NT-01, TG-01, AI-01; không suy ra hoàn thành từ UI hoặc issue checkbox |
| **Minor — docs/quality** | README trước audit mô tả email in log và Next version cũ; lint có 4 warnings (dashboard effect dependency và 3 img warnings) | Đã sửa 2 thông tin README theo code; warnings và các link context sau di chuyển còn cần owner xử lý, không trộn UI refactor vào audit |

### Artifacts và kiểm chứng đã thực hiện

- Tạo `postman/UITConnect.postman_collection.json` (schema v2.1), ba environment Local/Staging/VPS và `postman/README.md`. **155 requests / 62 unique REST operations**; có ordered workflows A–G, negative/security và scoped cleanup. Không có request AI/Settings/R2/WebSocket giả.
- Thêm `backend/tests/test_postman_collection.py` để chặn operation/auth/status drift, response-schema drift, secret trong environment exports và mất opt-in gates. Đây là regression test lâu dài, không phải generator/harness dùng một lần. Không thêm application dependency, migration hoặc persistent helper script.
- `python -m pytest -q --disable-warnings`: final full run có **390 passed, 0 failed/skipped, 40 warnings**, gồm 4 collection checks. Lần chạy đầu trước cài oasdiff có **372 passed / 14 failed** do thiếu checker, không phải application regression. Cài **oasdiff 1.39.0** bằng installer pin/checksum của repo; file compatibility chạy lại **20 passed**.
- `python -m scripts.check_api_contract --check-docs --export ../.tmp/openapi-audit.json`: pass, 62 operations khớp. `python -m scripts.api_baseline --verify`: pass, candidate reproducible (không phải approval). `python -m scripts.check_api_compatibility --candidate ../docs/openapi/candidate-v1.json --current ../.tmp/openapi-audit.json`: **No changes detected**.
- Postman official v2.1 JSON Schema validation bằng Ajv: pass. Newman 6.2.1 qua loopback Uvicorn + production routers/JWT + existing disposable SQLite fixture: final run **95 requests / 443 assertions passed / 0 failed**, **56/62 unique REST operations** được gửi; 60 catalog requests chủ động không gửi, không tính là pass. Hai full runs liên tiếp dùng run ID mới hoàn tất workflow/cleanup. G filesystem và expired JWT bật rõ trong test runtime.
- Workflow A–F và G filesystem đã kiểm chứng; không gửi email, không gọi OAuth provider hoặc R2. Sáu operations không gửi bằng Newman: Google login/callback, verify/resend stubs, forgot/reset. Backend/mock tests của chúng không được nâng thành live provider evidence. Không có rate-limit test vì app chưa có limiter.
- Frontend `npm run test:contract`: **14 passed, 0 failed/skipped**. `npm run lint`: **0 errors / 4 warnings**. `npm run build`: pass, Next.js 15.5.29, compilation/type validation/static generation hoàn tất. Không sửa frontend source.
- `docker compose config --quiet`: pass. `docker version --format '{{.Server.Version}}'`: không kết nối được Docker daemon. **Không chạy** Compose stack, SQL Server startup/migration/current revision/concurrency integration, staging smoke, Resend/OAuth/R2 live checks, remote deployment hoặc backup/restore. SQLite/mock không thay các gates đó.
- Test credentials/tokens chỉ ở ignored `.tmp` và disposable fixture; tracked exports để trống. Catalog/runner không log token/body. Không truy cập hoặc export backend secrets. Không commit/push/merge/provision/deploy, không chỉnh GitHub issue/PR/config.

Cần người dùng tự cấu hình origins Staging/VPS và test admin credentials trong private Postman environment; `run_catalog/run_disabled/run_external/run_media` mặc định false. Scenario A tạo user/peer credentials và IDs riêng mỗi lần. Các biến provider/database/JWT signing chỉ thuộc backend, tuyệt đối không đưa vào Postman. Chi tiết import, commands, prerequisites, cleanup limits và đồng bộ contract nằm trong `postman/README.md`.

**Merge decision:** collection/local checks sẵn sàng review; chưa đủ bằng chứng phê duyệt v1 baseline hoặc phát hành production. PR đề xuất: `test(api): establish validated Postman collection and environment-based regression testing` (liên quan #1, target `develop` sau review integration; chưa tạo PR).
| [#13 AU-03](https://github.com/zaabinh/SE347-UITConnect/issues/13) | Thiện | Open | Pending: rà soát auth 15/12 ghi nhận 16 mục (refresh rotation, token lưu dạng rõ, rate limit, user enumeration, localStorage, OAuth state/PKCE, verification tắt…) | Sửa mục 1–4 trước release; chốt với Na việc chuyển refresh token sang cookie (đổi API contract) |

## 2026-12-15 — PR #12 quality verification

Theo yêu cầu push và cập nhật [PR #12](https://github.com/zaabinh/SE347-UITConnect/pull/12), bộ context/Postman và các graph artifacts có sẵn đã được đưa lên `refactor/api-standard`; giữ README mới từ remote, chuẩn hóa một root `AGENTS.md` và sửa các link context. PR target là `develop`, liên quan #1; chưa merge hoặc deploy.

- SonarQube Cloud tại code commit `31dd388f93e442dec0be3ee5b8cc1d9779361980`: **Quality Gate OK; 0 bugs, 0 vulnerabilities, 0 code smells**. Sửa CLI argument/path handling, dependency installation trong CI, renderer complexity/regex, assertions và frontend API helpers; không đổi HTTP schema/auth policy hoặc phê duyệt baseline.
- `backend/requirements-ci.txt` là lock Python 3.12/Linux có hash cho runtime/test dependencies, cần để CI chỉ cài wheel đã xác minh. Frontend lock cập nhật `cross-spawn` 7.1.2 và `minimatch` 11.0.13 sau audit failure; không thêm direct dependency.
- Local: `scripts.render_api_contract` và `scripts.check_api_contract --check-docs` pass với 62 operations. Full pytest có **397 passed, 1 failed** (401 sau khi máy tạm ngưng dài); chạy lại test đó cùng compatibility, contract, frontend inventory, deployment smoke, Postman và app tests đạt **62 passed**. Không ghi nhận full run bị gián đoạn là all-pass.
- Frontend local: typecheck và 14 consumer contract tests pass; production build tạo 18 static pages. Lint không có error, còn 4 warning sẵn có. CI trên commit mới cần xem kết quả run thực tế; các kết quả local không thay SQL Server integration hoặc staging smoke.
- Compatibility workflow đã qua dependency install, contract consistency, candidate provenance và regression steps, rồi dừng đúng tại trusted-baseline gate: `API_CONTRACT_BASELINE_COMMIT` còn trống. Owner cần phê duyệt baseline riêng; không dùng candidate của PR để làm gate xanh. Review về avatar upload cho profile chưa hoàn thành vẫn cần xử lý trước quyết định merge.

Không thêm migration, đổi cloud resources hoặc gửi email thật trong lượt này. Chưa kiểm tra staging/browser/live provider delivery.

## 2026-12-15 — Phân công maintainer, runbook cutover và dọn tài liệu API

- **Phân công API maintainer** theo bảng phân công nhóm: Bình (Architecture & DevOps), Thiện (Auth & User), Đông (Posts & Community, Admin & Moderation), Chiều + Duy (Feed, Search & Recommendation), Đăng (Notifications), Na (Frontend). Cập nhật mục 18, 19, 21 của `docs/API_CONTRACT.md` qua `backend/tests/frontend_api_inventory.json` và `scripts/render_api_contract.py`; không còn maintainer TBD.
- **`docs/API_ENDPOINTS.md` đã bị xóa** trong PR #12; README, `AGENTS.md`, `PRODUCT_CONTEXT.md` chỉ tham chiếu `docs/API_CONTRACT.md` làm nguồn duy nhất.
- **Runbook mới** [API_V1_CUTOVER_RUNBOOK.md](API_V1_CUTOVER_RUNBOOK.md): thứ tự cutover v1 (DB → backend → smoke → frontend rebuild → browser), rollback và hướng dẫn chuyển checklist mục 21 khỏi Pending. Ghi nhận: chưa có GitHub Environment nào cho workflow migration; `render.yaml` chưa có Outbox worker và `RESEND_API_KEY` nên email production chưa gửi được; upload trên Render free không bền.
- **Baseline OpenAPI v1 đã duyệt:** Bình (owner API governance #1) duyệt `docs/openapi/approved-v1.json` từ commit `fa33563` (trùng byte với candidate, không đổi API). Repository variable `API_CONTRACT_BASELINE_COMMIT` trỏ tới commit chứa snapshot đã duyệt. Mục "Blocker — release evidence" ở section 9 (07/12) không còn áp dụng.
- **Auth review** đóng gói thành issue [#13](https://github.com/zaabinh/SE347-UITConnect/issues/13) gán Thiện.
- Kiểm chứng local: `scripts.render_api_contract`, `scripts.check_api_contract --check-docs` pass (62 operations); `pytest tests/test_frontend_api_inventory.py` 11 passed; OpenAPI hiện tại trùng byte với `candidate-v1.json`.

## 2026-12-21 — INF-01 remaining-work audit

Phạm vi: [INF-01 #2](https://github.com/zaabinh/SE347-UITConnect/issues/2), `origin/develop` tại `7c5b1c5`; working branch `fix/migration-runner-firewall` tại `8ed4de2` chỉ thêm workflow migration và hướng dẫn OIDC. Issue vẫn mở, chưa có comment/bằng chứng chốt DoD hoặc PR hardening riêng trong kết quả kiểm tra GitHub. [PR #22](https://github.com/zaabinh/SE347-UITConnect/pull/22) chưa tích hợp vào HEAD develop này và không triển khai Outbox worker.

| DoD / hạng mục | Bằng chứng hiện có | Việc còn lại |
| --- | --- | --- |
| Atomic enqueue / transaction boundary | `enqueue_email` yêu cầu UoW; token và event commit/rollback cùng nhau; sender gọi sau khi transaction claim đóng | Chốt contract `email.send` với Thiện/Đăng; thay đổi shared email payload/transport thuộc phối hợp AU-01/NT-01, không viết lại nghiệp vụ Auth |
| Lease / idempotency / retry | Lease 5 phút, conditional claim, token bảo vệ stale ack, backoff và trạng thái failed; event ID truyền cho sender | Bổ sung test worker đồng thời trên SQL Server, crash sau provider acceptance/trước ack, timeout và process shutdown. Test hiện tại chủ yếu SQLite; SQL Server verifier chỉ có dispatch tuần tự, test concurrent trong script là migration lock |
| Retry budget khi crash | Harness SQLite tái hiện 9 lần claim/reclaim sau lease hết hạn, event vẫn `processing` với `attempts=9` | Chốt và thực thi giới hạn cho crash/reclaim: hiện giới hạn 8 chỉ nằm ở nhánh `finish(error)`, không nằm trong eligibility/claim |
| Delivery outcome / monitoring | Error class được lưu an toàn; worker chỉ log khi `dispatch_one` ném lỗi ra ngoài | Harness xác nhận sender lỗi bị giữ trong dispatcher: `--once` kết thúc bình thường, không log kết quả gửi, event trở lại pending. Cần tín hiệu phân biệt processed/retried/failed, event ID/attempt an toàn, queue age/failed/stale-lease monitoring |
| Deployment / smoke | CLI riêng có SIGINT/SIGTERM và dispose; Docker Compose có profile `outbox`; runbook transaction có hướng dẫn cơ bản | `render.yaml` chỉ có API; tại workspace Render đã xác nhận không thấy worker UITConnect riêng. Chốt nơi chạy worker với lựa chọn giữ Render free, cấu hình sender/provider, kiểm tra graceful shutdown và staging delivery được cấp phép |
| Failed-event operations / privacy | Chỉ lưu tên exception; payload processed được xóa; tài liệu cảnh báo payload pending/failed chứa dữ liệu riêng tư | Bổ sung thao tác inspect/retry/purge với kiểm tra expiry và idempotency window, chính sách retention và cảnh báo; chưa có bằng chứng smoke staging/provider thật |

Kiểm chứng thực chạy từ `backend/`: `.venv/Scripts/python.exe -B -m pytest -q -p no:cacheprovider tests/test_db_transactions.py tests/test_auth_transactions.py` → **21 passed**, 13 deprecation warnings. Harness tạm dùng SQLite in-memory và sender mock xác nhận hai khoảng trống retry/monitoring ở trên; mô phỏng provider acceptance rồi lỗi ack, hết lease và gửi lại giữ nguyên idempotency key thành công. Không gửi email thật, không chạy migration hay truy cập DB production; kết quả này không thay SQL Server multi-worker integration hoặc staging smoke. Không sửa code/issue/remote configuration trong lần audit.
