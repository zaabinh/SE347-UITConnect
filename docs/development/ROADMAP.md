# UITConnect V2 — Roadmap

> Cập nhật: 2026-12-07. Lộ trình đề xuất dựa trên issue/backlog đã thống nhất; không phải cam kết tất cả hạng mục đã được giao hoặc deadline đã phê duyệt.
> Đọc [PRODUCT_CONTEXT.md](PRODUCT_CONTEXT.md) trước; xem [PROJECT_STATUS.md](PROJECT_STATUS.md) cho trạng thái từng issue và branch. Kiến trúc và ranh giới module xem [ARCHITECTURE.md](ARCHITECTURE.md); cách nghiệm thu xem [TESTING.md](TESTING.md).

## 1. Chiến lược triển khai

Ưu tiên luồng end-to-end thực sự sử dụng được, rồi tăng chất lượng, realtime và AI. Giữ Modular Monolith; tránh big-bang merge. Dùng P0/P1/P2 cho priority và milestone dưới đây cho thứ tự phụ thuộc (không đồng nhất priority với thời gian). Một task có thể chuẩn bị độc lập trước khi dependency được merge, nhưng chỉ tích hợp/đổi contract khi đã thống nhất.

| Milestone | Mục tiêu | Exit gate |
|---|---|---|
| M0 — Foundation | Contract, kiến trúc, boundaries, môi trường, baseline | API/DB/FE baseline rõ, không tạo API/schema cạnh tranh |
| M1 — Core correctness & integration | Auth, email, media, feed/search, UI thật | Luồng core E2E và moderation đúng quyền, tests + staging smoke |
| M2 — Experience & intelligence | Settings, tags, notification realtime, recommendation, AI có giới hạn | Feature có API thật, UX ổn, evaluation/benchmark và fallback |
| M3 — Release & demo | Hardening, performance, deploy, documentation | Release checklist, smoke/regression, backup/rollback, demo scenario |

Mốc speed-run P0–P2 khoảng 13/12 từng được trao đổi. Tại snapshot 07/12, còn nhiều nhánh chưa merge và chưa có bằng chứng staging. Dùng mốc này làm **target tham khảo cho core/demo**, không cam kết hoàn tất toàn bộ M0–M3. Cần re-plan nếu dependency chính chưa ổn định.

## 2. M0 — Foundation (Wave 1)

| ID / Issue | Priority | Owner | Deliverable / gate |
|---|---|---|---|
| [API-01 #1](https://github.com/zaabinh/SE347-UITConnect/issues/1) | P0 | Bình | REST v1 contract + frontend inventory + OpenAPI candidate; review breaking changes và integration |
| [INF-01 #2](https://github.com/zaabinh/SE347-UITConnect/issues/2) | P0 | Bình | Outbox claim/retry/recovery/idempotency, separate worker, smoke/runbook |
| [FE-01 #3](https://github.com/zaabinh/SE347-UITConnect/issues/3) | P0 | Na | Feature boundaries, API client migration plan, không regression |
| [FE-03 #4](https://github.com/zaabinh/SE347-UITConnect/issues/4) | P0 | Na | UI action → real API matrix; loại mock active, ẩn unsupported UI |
| [MD-01 #5](https://github.com/zaabinh/SE347-UITConnect/issues/5) | P0 | Đông + Bình | R2 design đã duyệt có điều kiện; adapter, verification, schema, API, R2 env và staging integration |
| [AU-01 #6](https://github.com/zaabinh/SE347-UITConnect/issues/6) | P0 | Thiện | Shared Resend adapter, HTML/text, provider errors, outbox enqueue contract |
| [AI-01 #7](https://github.com/zaabinh/SE347-UITConnect/issues/7) | P0 | Duy + Chiều | AI use cases, shared AI Service extraction/serving, data flow/permission/evaluation, internal API và local handoff (Duy + Chiều) |
| [NT-01 #8](https://github.com/zaabinh/SE347-UITConnect/issues/8) | P0 | Đăng | Notification matrix, channel/event contracts, delivery/realtime design |

**Documentation gate (bổ sung, đề xuất):** tích hợp bộ context 6 file cùng canonical API contract khi API-01 được duyệt. Trên nhánh API đã có `AGENTS.MD`; chuẩn hóa thành một `AGENTS.md`, không giữ cả hai. Không tạo thêm issue chỉ để duy trì bộ tài liệu này nếu có thể gộp vào PR documentation.

**M0 sequencing:** Bình xử lý API integration và xác nhận shared files; Đông/Thiện/Đăng/Duy chuẩn bị domain logic, contracts và mocked tests song song. Na có thể audit/refactor không đổi API trong lúc chờ baseline. Không để tài liệu thiết kế là lý do trì hoãn tất cả công việc độc lập.

## 3. M1 — Core correctness & integration

Các ID có ghi “backlog” bên dưới chưa tồn tại dưới dạng issue tại snapshot; chỉ tạo khi tech lead yêu cầu.

| ID | Priority | Owner | Phạm vi và phụ thuộc |
|---|---|---|---|
| AU-02 (backlog) | P0 | Thiện + Na (FE) | Verification/resend thật, password reset, onboarding, password policy, redirect; AU-01 + INF-01 + NT-02 interface |
| AU-03 (backlog) | P0 | Thiện | Auth security audit **và khắc phục**: refresh rotation/reuse, session revocation, rate limit, OAuth callback/token handling; review với Bình; không chỉ audit rồi để lỗi nghiêm trọng tồn tại |
| NT-02 (backlog) | P0 | Đăng | Shared HTML/plain text templates, verification/reset trước; làm song song AU-01, không chờ logo |
| [FD-01 #25](https://github.com/zaabinh/SE347-UITConnect/issues/25) | P0 | Chiều | Feed ranking/pagination, deterministic ordering, visibility, baseline tests |
| [FD-02 #25](https://github.com/zaabinh/SE347-UITConnect/issues/25) | P1 | Chiều | Search Unicode/tiếng Việt, SQL Server indexes/query plans; kế thừa FD-01 baseline |
| FE-02 (backlog) | P1 | Na | Typed API client, server state, invalidation; API-01 + FE-01 |
| MD-01 #5 (tiếp tục) | P0 | Đông + Bình + Na | Chốt schema/Alembic, HTTP lifecycle, quota, verification resource limits, R2/Render smoke, tích hợp cover |
| MD-02 (backlog) | P1 | Đông | Media lifecycle với post/moderation, cleanup/orphan, legacy cutover, avatar khi core ổn; phân định overlap MD-01, không làm lại |

### Auth/Email integration contract

- Bình: Outbox reliability, deployment; cấp Resend secret và sender verified. Đăng: template contract + email templates. Thiện: Resend delivery + Auth API. Na: UX/register/verify/login/complete-profile/logout, password feedback, refresh/error handling.
- Định nghĩa verification token single-use/expiry, reset token lifecycle, server-side password policy, rate limiting (phù hợp deployment), access/refresh token security và onboarding state. Tắt/bật Google OAuth theo phạm vi đã duyệt; không coi OAuth hiện có là an toàn trước review.
- Đăng ký không auto-verify giả. Frontend redirect theo authoritative server state. Không lấy secret/credential thật để chạy test mặc định.

### Media acceptance gates

- 2 private + 1 public assets bucket/môi trường; token dev/staging/prod tách riêng; runtime không có quyền ghi public assets. Bình sở hữu Cloudflare account/CORS/secrets/deploy.
- JPEG/PNG một frame, 5 MiB, 4096 px/chiều, 8 triệu pixel; chỉ tăng 16 triệu sau benchmark Render. Bounded read/decode/re-encode, kiểm soát concurrency và không I/O trong SQL transaction dài.
- PUT TTL 300s, quota và abuse monitoring. GET 60s restricted / 300s active, frontend refresh. Chấp nhận capability đã cấp còn hạn; không tuyên bố hard ingress limit.
- 4 endpoints đề xuất: upload-intents, completion, access-url, delete. Idempotent complete và 202 retry, error contract theo API-01. `cover_media_id` nullable, attach transaction + unique constraint phù hợp SQL Server; share tôn trọng quyền bài gốc.
- Orphan 24h, soft-deleted post 7 ngày, temp cleanup sau expiry + buffer và lease check; Render Cron Job là phương án đã đề xuất, deployment/cost cần xác nhận. Đông viết schema/migrations/backfill/cleanup; Bình review và deploy. Expand → backfill → cutover → contract; không xóa legacy trước khi có bằng chứng.

## 4. M2 — Product experience & intelligence

| ID | Priority | Owner | Scope / gate |
|---|---|---|---|
| [TG-01 #9](https://github.com/zaabinh/SE347-UITConnect/issues/9) | P1 | Chiều + Na | Semantic tags theo title/content + interests; existing tags, fallback, benchmark CPU/RAM, editor debounce; tag navigation/filter URL/hashtag search |
| [FD-03 #25](https://github.com/zaabinh/SE347-UITConnect/issues/25) | P1 | Chiều | Recommendation baseline, cold-start, Precision@K/NDCG@K, coverage/diversity và evaluation split |
| ST-02 (backlog) | P1 | Đăng | Preferences persistence, channel policies, security emails không bị opt-out; NT-01 |
| ST-01 (backlog) | P1 | Na | Settings UI theo API thực có: account/security/notifications/personalization; FE-01 và domain contracts |
| AI-02 (backlog) | P1 | Duy | Permission-aware retrieval, provenance, latency/cost/quality evaluation; AI-01 |
| Realtime (planned; ID chưa chốt) | P1/P2 | Đăng + Bình + Na | JWT handshake, per-user connection, heartbeat/reconnect, persisted notification resync, Redis Pub/Sub nếu multi-instance; live comments/engagement/moderation theo scope |

### TG-01 implementation principle

Prototype pretrained multilingual embedding model nhẹ (issue đề xuất `intfloat/multilingual-e5-small`), cache tag embeddings, ưu tiên nội dung bài hơn interests, fallback lexical/interests/popularity. Không LLM hosted inference/fine-tuning cho tag suggestion; dùng chung AI Service tách CoreAPI theo AI-01, không tạo service riêng cho tags. Chỉ suggestion tag hiện tồn tại; không auto-attach hoặc bypass moderation. Na dùng `/tags/[slug]`, `/feed?tag=...`, URL source of truth và `#tag` search, tránh tự tạo backend API nếu feed/filter hiện có đáp ứng. Nhánh `NhatAnh` có prototype frontend nhưng cần kiểm tra compatibility với API v1 và backend model trước khi coi TG-01 hoàn tất.

### AI và realtime scope gate

AI Draft/Discussion Assistant chỉ là use cases cần xác nhận. Đánh giá user value, quyền truy cập dữ liệu, fallback và chi phí trước implementation. Redis không bắt buộc ở giai đoạn single instance nếu chưa có nhu cầu. Direct messaging/online presence không thuộc scope hiện tại.

## 5. M3 — Release & demo

- Regression end-to-end: register/verify/onboarding, create/edit với media, approval/rejection, share visibility, tag discovery, interactions, notification/preferences và admin workflows.
- Quality gates: backend pytest, FE build/typecheck/lint theo cấu hình thực tế, contract compatibility, SQL Server migration/integration, browser/staging smoke tests.
- Security: ownership/authorization, token lifecycle, secrets, CORS, upload abuse, media access, rate limits, log redaction.
- Ops: staging/prod env, migration trước API startup, worker/cleanup process, health/monitoring, backup/restore và rollback, CI/CD gates. Render free resource limitations phải benchmark; không khẳng định load capacity trước đo.
- Demo: trình bày luồng sinh viên tìm/chia sẻ kiến thức, content discovery, moderation và UX; chỉ trình diễn feature đã nghiệm thu, ghi rõ phần prototype nếu có.

## 6. Dependency / merge order

```mermaid
flowchart TD
  API[API-01: candidate to approved baseline] --> FE[FE-02 and API integration]
  API --> MEDIA[MD-01 HTTP and DB integration]
  API --> AUTH[AU-02/03 Auth contracts]
  API --> TAG[TG-01 backend API]
  FE01[FE-01 / FE-03] --> FE
  FE01 --> TAG
  INF[INF-01 Outbox] --> AUTH
  EMAIL[AU-01 Resend] --> AUTH
  TPL[NT-02 Templates] --> AUTH
  NT[NT-01 Notification design] --> TPL
  NT --> PREF[ST-02 Preferences]
  PREF --> SET[ST-01 Settings]
  CF[Cloudflare config: Binh] --> MEDIA
  MEDIA --> LIFE[MD-02 lifecycle/cutover]
  FD[FD-01 Feed baseline] --> DISC[FD-02/03]
  AI[AI-01 shared AI Service] --> RET[AI-02 retrieval]
  AI --> TAG
  AI --> DISC
  NT --> RT[Realtime integration]
  FE --> CORE[Core E2E]
  AUTH --> CORE
  MEDIA --> CORE
  CORE --> RELEASE[Release gates and demo]
  DISC --> RELEASE
  TAG --> RELEASE
```

Arrows biểu diễn dependency nghiệm thu/tích hợp, không có nghĩa phải chờ mọi code xong mới bắt đầu. Các module chuẩn bị tests/interfaces song song; phối hợp trước khi sửa `app/factory.py`, core schemas, shared FE client, Alembic head hoặc shared event contract.

## 7. Planning and execution policy

- Mỗi issue: mô tả tiếng Việt, scope, owner, reviewer, suggested PR, hướng dẫn, dependencies và DoD. Giữ một assignee chính trừ co-ownership rõ ràng như TG-01.
- Chỉ tạo/đóng issue, merge PR hoặc thay đổi scope khi tech lead yêu cầu. PR nhỏ, vào `develop`, link issue, test evidence và known limitations. Không push trực tiếp develop tùy tiện.
- Áp dụng [AGENTS.md](../AGENTS.md) cho mọi coding task; dùng [TESTING.md](TESTING.md) để chọn quality gates theo phạm vi.
- Agent không viết thêm scripts, ADR hoặc report trùng lặp chỉ để đọc/ghi file. Chỉ tạo artifact lâu dài nếu phục vụ workflow thực tế và được duyệt.
- Cập nhật PROJECT_STATUS khi có PR/merge, blocker, quyết định hoặc kết quả test mới. Không đưa progress % thiếu denominator/bằng chứng.

Nguồn: GitHub issues #1–#9 và backlog đã thống nhất trong nhóm; [MD-01 design](https://github.com/zaabinh/SE347-UITConnect/blob/7998ab1cb6d53a46da6472375533009909328e17/docs/MEDIA_R2_DESIGN_vi.md). Roadmap là bản tổng hợp kế hoạch, không thay thế issue description hoặc API contract.


### AI Service serving and deployment (decision 21/12/2026)
- CoreAPI giữ modular monolith; một AI Service độc lập dùng HTTPS REST/JSON + service token, không truy cập DB trực tiếp. AI down không làm CoreAPI mất khả năng phục vụ; Feed/Search/Tags fallback baseline và AI-only use cases báo unavailable rõ ràng.
- Duy và Chiều phối hợp #7: một Dockerfile, Compose local optional, config/tài liệu internal API, model provisioning và local test/benchmark evidence. Chiều xử lý feed/search/tag integration (#25, #9, PR #24), Duy provider/inference và contract (PR #11). Không yêu cầu hai thành viên deploy cloud.
- Bình phụ trách triển khai #2, thử Render Free instance riêng nếu phù hợp tài nguyên, cân nhắc VPS; staging/production smoke, secrets, TLS và feature flag activation sau evidence. Đây là target, chưa xác nhận đã deploy.
