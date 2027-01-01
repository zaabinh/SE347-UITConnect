# UITConnect V2 — Architecture

> Baseline verified from `develop` at `12fafeaccdf74ca82111d201dc7acc4eb19ee5be`; checked 2026-12-07. Target diagrams include planned components, not deployment evidence. AI Service decision updated 2026-12-21; the separate service is a target, not an implemented or deployed component on develop. This is a concise architectural map, not a replacement for the API contract, database schema, migration runbook or media design.

Read [PRODUCT_CONTEXT.md](PRODUCT_CONTEXT.md) for product intent, [PROJECT_STATUS.md](PROJECT_STATUS.md) for branch state, [ROADMAP.md](ROADMAP.md) for sequencing. Team ownership is defined in Product Context.

## 1. Architectural drivers and boundaries

- Student forum with personalized discovery, community interactions and moderation; prioritize correct permissions and a working end-to-end experience over speculative scale.
- Small student team with parallel feature development; stable module and API boundaries reduce conflicts.
- SQL Server as authoritative persistent application store; object storage for media in the target architecture.
- Keep CoreAPI as one modular monolith and one web client. Extract model/provider serving into a single optional, independently deployed AI Service; keep business rules, authorization and persistence in CoreAPI. Workers may remain separate processes sharing the backend image and DB.
- Explicit transaction boundaries, predictable failure behavior, reproducible migrations and controlled environment configuration.
- Render configuration in `develop` uses a Free web service; do not infer actual capacity, worker availability or production status. Benchmark before introducing resource-intensive models/image verification.

## 2. C4 Level 1 — System context

```mermaid
flowchart LR
  G[Guest] -->|Registration and login| U[UITConnect]
  S[Student] -->|Discover and publish content, interact| U
  A[Admin] -->|Moderate posts, reports, accounts and tags| U
  U -->|Transactional email| R[Resend]
  U -.->|Optional OAuth, security review required| O[Google Identity]
  U -.->|Target media storage| C[Cloudflare R2]
  U -.->|Approved AI use cases only| M[Model provider or local model]
```

Solid arrows describe core system interactions or an integration present in code (Resend still requires configuration and worker). Dashed arrows highlight conditional or target integrations. The guest does not automatically have access to authenticated content.

## 3. C4 Level 2 — Containers (baseline and target delta)

### Baseline on develop

```mermaid
flowchart LR
  B[Browser] --> F[Next.js web application]
  F -->|REST / JWT, legacy paths| API[FastAPI modular monolith]
  API -->|SQLAlchemy| DB[(SQL Server)]
  API -->|Legacy uploads| FS[Local filesystem]
  DB -->|Durable email events| W[Optional Outbox Worker]
  W -->|HTTP provider API| R[Resend]
  M[Alembic migration process] --> DB
```

- Backend: `backend/app/__main__.py`, `app/factory.py`, `app/main.py`, `app/core/` and `app/db/`; startup command `python -m app`. Router registration in factory defines effective API paths.
- Frontend: [FE-01 module map](#frontend-modules-fe-01) covers the current checkout. The diagram above describes the earlier baseline.
- Optional outbox: `backend/app/db/outbox.py`, `backend/scripts/outbox_worker.py`; run independently of API. Existing password reset produces durable email events.
- Deployment/migrations: `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `render.yaml`, `.github/workflows/`. See README and [Alembic runbook](../../backend/alembic/README.md).

### Frontend modules (FE-01)

Paths below are relative to `frontend/`. The 20 App Router pages select a screen and keep route configuration in `app/`. The root layout mounts the language and toast providers and post storage cleanup. Both `/create` and `/post/create` select the same screen. `/tags/[slug]` and `/feed` reuse the feed screen and list. See the [FE-03 UI audit](FE03_UI_AUDIT.md) for action availability and access rules.

| Previous location | Owner and entry points | State and dependencies |
| --- | --- | --- |
| `app/page.tsx`, `components/landing/` | `features/landing/` | Landing selects the login or registration form by dynamic import from auth. |
| Auth pages, `components/auth/`, `lib/authRedirect.ts`, `lib/useAuthGuard.ts` | `features/auth/` | Login, registration, password recovery and callback screens own form and redirect state. The verification page confirms the emailed link and can request a new one. The guard checks the session and supports retry. |
| Profile and completion pages, `components/profile/`, `lib/profileApi.ts` | `features/users/` | Profile tabs, follow state and edits use auth, navigation, media and tags. `FollowButton` is also used by posts. |
| Post pages, `components/post/` except PostList, `components/report/`, `components/app/` | `features/posts/` | Editor drafts, detail, comments, reports and interactions use auth, navigation, users, media and tags. Detail reads similar posts from `feed/api.ts` and offers retry on failure. |
| Feed page, `components/feed/`, `components/post/PostList.tsx` | `features/feed/` | The URL owns the tab, tag slug and search text. Sort order and visible item count stay local. Like and bookmark selections update after a successful write. The list uses auth, navigation, users, tags and the public post card, mappers and actions. |
| `lib/forumApi.ts`, `lib/types.ts` | `features/{posts,feed,tags}/api.ts`, `features/{posts,feed,users}/types.ts` | Posts owns writes, comments and reports. Feed owns list and recommendation queries. Tags supplies the catalog to profiles and editors. Feed and post detail resolve display names to slugs with `tags/useTagCatalog.ts`. Post response types are shared through type-only imports. |
| `components/layout/`, `lib/useResponsiveSidebar.ts` | `features/navigation/` | Sidebar and Topbar coordinate menus, search callbacks, responsive state, logout and the notification menu. |
| Notification logic in Topbar and `profileApi.ts` | `features/notifications/` | `NotificationMenu` loads items when opened and owns read, delete and error state. |
| Dashboard page, `components/dashboard/`, `lib/adminApi.ts` | `features/admin/` | Dashboard owns moderation data, filters and pagination. It uses navigation. |
| Settings page | `features/settings/screens/SettingsPage.tsx` | Redirects old links to `/profile/edit`. Settings mutations remain future work. |
| `lib/mediaApi.ts`, `components/ui/AvatarPicker.tsx` | `features/media/` | Existing upload client and picker. Callers retain their form state. |
| Remaining `components/ui/`, `lib/axios.ts`, i18n, dates and debounce | `shared/ui/`, `shared/api/axios.ts`, `shared/i18n.tsx`, `shared/dateTime.ts`, `shared/hooks/` | UI primitives, providers and utilities depend only on shared code and external libraries. |

#### Import conventions

- Use `@/features/<owner>/<module>` for public exports. A file at the feature root is an entry point, for example `posts/PostCard`, `auth/LoginForm` or `users/api`. Keep `components/` private. Only routes import another module's `screens/`. Features never import `app/`.
- Use `import type` for cross-feature types. Keep query modules independent of screens. The feed list imports `posts/api` and post detail imports `feed/api`. Neither client imports the other's UI. Avoid barrels that re-export both screens and services.
- All HTTP calls use the single Axios instance from `@/shared/api/axios`. It owns origin resolution, session storage and refresh coordination. Auth operations live in `features/auth/api.ts`. Keep request and response types beside their owner. Update the [consumer inventory](../../backend/tests/frontend_api_inventory.json) when moving a call, then regenerate the [API contract](../API_CONTRACT.md).
- Keep password feedback and redirect policy in auth, future account controls in settings and upload changes in media. FE-03 covers the separate audit of visible actions and placeholders.
- Run `npm run test:contract` from `frontend/` and `python -m pytest -q tests/test_frontend_api_inventory.py` from `backend/`. The latter checks local import cycles, layer boundaries and reachability from pages. Verify runtime behavior separately in the browser.

### Target delta (not all merged)

```mermaid
flowchart LR
  B[Browser] --> F[Next.js feature-based client]
  F -->|HTTPS REST v1| API[CoreAPI — FastAPI modular monolith]
  API -.->|HTTPS REST JSON + service token| AI[AI Service — independent FastAPI container]
  AI -.->|Approved provider API| G[Gemini]
  API --> DB[(SQL Server)]
  API -->|Sign PUT and verify| T[(R2 private uploads)]
  B -->|Presigned PUT| T
  API -->|Write verified image and sign GET| P[(R2 private media)]
  B -->|Presigned GET| P
  B -->|Public HTTPS logo| L[(R2 public assets)]
  DB --> W[Outbox Worker]
  W --> R[Resend]
  J[Media cleanup job] --> DB
  J --> T
  J --> P
  F -.->|WebSocket with auth and resync| API
  API -.->|Pub/Sub if multi-instance| X[(Redis)]
```

R2 design/implementation is on the MD-01 feature branch, REST v1 candidate is on the API-01 branch, and WebSocket/Redis are planned. Cleanup job scheduling is proposed via Render Cron Job, not confirmed deployed. Do not replace legacy storage before coordinated cutover. Azure SQL/external SQL Server, Vercel and Render are deployment targets described in README; exact live environment topology must be confirmed.

## 4. C4 Level 3 — Backend components and module map

```mermaid
flowchart TB
  H[HTTP routers and auth dependencies] --> A[Application services]
  A --> D[Domain rules and policies]
  A --> R[Repositories]
  A --> U[Unit of Work]
  A --> C[Cross-module public interfaces]
  R --> S[SQLAlchemy Session]
  U --> S
  S --> DB[(SQL Server)]
  A -.->|After commit or outside write transaction| I[External I/O adapters]
  C -.->|Approved module contracts| O[Other domain application services]
```

The diagram is a conceptual boundary model, not a promise that every existing module already follows a strict clean-architecture layout. Follow local conventions and tests; do not rewrite solely to match the diagram.

| Module under `backend/app/modules/` | Responsibility | Boundary / integration |
| --- | --- | --- |
| `auth` | Identity, credentials, sessions, token flows | Auth dependencies expose current identity; uses users and email/outbox interfaces |
| `users` | Profile, onboarding data, following | Own user state and relationship rules |
| `posts` | Post lifecycle, tags, shares, likes, bookmarks | Content ownership and moderation visibility; legacy upload currently resides here |
| `comments` | Comment tree, replies and related actions | Validate post visibility and parent relationship |
| `feed` | Feed/search/recommendations | Read-oriented use cases; ranking/filter/pagination; respect visibility |
| `moderation` | Admin workflows, reports, status changes | Authorized moderation, audit records, notification events |
| `notifications` | Persisted notification records and REST actions | Notification events, read state; preferences/realtime target |
| `media` (target branch) | R2 lifecycle, ownership, storage adapter, verification | Separate storage concerns; attach to post via authorized application operations |
| `ai` | AI Draft and admin-only moderation advice on pending posts: feature flags, user and global quota, tag mapping, quote checks, safe errors. Discussion Assistant with permission-aware retrieval is planned | Calls separate AI Service through `AIServiceClient`; reads tags and pending posts through `posts`; no other module imports it; no model runtime in CoreAPI; no bypass of content visibility |

Shared infrastructure: `app/core/config.py`, `security.py`, `exceptions.py`, `schemas.py`, `lifespan.py`; `app/db/session.py`, `repository.py`, `uow.py`, `outbox.py`. Inspect actual imports before changing shared boundaries. The API-01 candidate adds media module with legacy filesystem upload; it is not the same as fully integrated R2.

### Independent AI Service — target boundary (decision 2026-12-21)

CoreAPI and AI Service share a monorepo but are independently buildable/runnable containers. CoreAPI remains the modular monolith, public API v1 owner and only client-facing API. AI Service is a shared Python/FastAPI runtime for Chiều's multilingual embedding model (MiniLM INT8/ONNX candidate) and Duy's Gemini provider/prompt inference for approved Draft/Discussion use cases. This does not imply that every domain becomes a microservice. No AI Service implementation, external deployment, model capacity or production activation is claimed yet.

| CoreAPI (`backend/`) | AI Service (`ai-service/`, target) |
| --- | --- |
| User JWT, permissions, user-level rate limits, quota and public DTOs | Service-to-service token auth, input validation, model/provider concurrency and quotas |
| SQL Server, candidate retrieval, visibility checks, Feed/Tags ranking, RRF and pagination | Load pinned model/tokenizer once, batched embedding/inference, provider abstraction and prompt templates |
| Permission-aware context preparation and post-inference revalidation | Consume only authorized minimal DTO/context from CoreAPI; no direct application DB, ORM, CoreAPI imports or user JWT |
| Shared AI client, timeout/error handling, feature flags and baseline fallback | Independent health/readiness, bounded cache and resource limits, sanitized model metrics |

**Repository and deployment:** one `ai-service/Dockerfile`, separate dependency lock/config and `ai-service/.env.example` (placeholders only); extend root Compose with optional AI profile and local isolated network; CoreAPI must not depend on AI readiness at startup. Compose may use internal HTTP for local development only. Staging/production use HTTPS (including Render public service URL if Free plan), verified certificates, server-to-server token; VPS may terminate TLS at a reverse proxy. No browser access, permissive CORS or shared DB credentials for AI Service. Keep Gemini API key only in AI Service. Model artifact provisioning must pin revision/checksum/license and compatible CPU instructions; build/bundle or initialize once with verification, never download weights per request. Do not commit weights or secrets.

**Ownership:** Duy (AI Draft/Discussion and provider gateway) and Chiều (embedding, semantic search/tag suggestions and recommendation integration) coordinate one service, Dockerfile, Compose, config, internal API examples, build/run/test documentation and local benchmarks/failure evidence. Bình owns infrastructure, secrets, TLS, Render/VPS, staging/production smoke and activation. Related work: [AI-01 #7](https://github.com/zaabinh/SE347-UITConnect/issues/7), [TG-01 #9](https://github.com/zaabinh/SE347-UITConnect/issues/9), [INF-01 #2](https://github.com/zaabinh/SE347-UITConnect/issues/2), [PR #24](https://github.com/zaabinh/SE347-UITConnect/pull/24), [PR #11](https://github.com/zaabinh/SE347-UITConnect/pull/11).

#### CoreAPI → AI Service communication (proposed internal contract)

Use HTTPS REST/JSON with a shared typed `AIServiceClient` interface (e.g. httpx pooled client appropriate to sync/async caller, lifecycle-managed). Version internal routes independently of public API v1. Only CoreAPI invokes them; no frontend changes or public OpenAPI break without API-01 review. Illustrative proposed routes, not currently implemented:

| Internal endpoint | Purpose / payload |
| --- | --- |
| `GET /health` | Process liveness; no model load or dependency probe |
| `GET /ready` | Readiness of configured model/provider capabilities; return bounded status, no secret details |
| `POST /internal/v1/embeddings` | Bounded batch of texts and request IDs → normalized vectors, dimension, model/revision; CoreAPI validates shape/count/finiteness and model compatibility |
| `POST /internal/v1/draft` | Authorized prompt input and bounded options → draft text |
| `POST /internal/v1/discussion` | Authorized public context DTOs and prompt → answer/source references restricted to supplied context |

- Use `Authorization: Bearer <service-token>` on inference routes, distinct from end-user JWT, configured from secrets per environment. Reject invalid/missing token; validate TLS; rate-limit and bound payload/batch/concurrency; avoid logging token, prompt, drafts or raw content. Health probes expose only minimal status and may be unauthenticated for platform probes.
- Suggested settings (names to confirm during implementation): `AI_SERVICE_URL`, `AI_SERVICE_TOKEN`, `AI_SERVICE_ENABLED=false`, per-use-case flags, connect/read/overall deadlines, concurrency/cache/token budgets and model identifiers. Use production-safe configuration; do not switch `APP_ENV=production` to development to enable AI. Keep features off until verified. Initial search/tag deadline budget should be short (e.g. connect 200ms, total 1s as a starting target, tune from measured latency); Draft/Discussion can use a separate bounded longer deadline. No unbounded retries; for interactive calls prefer immediate fallback, optionally one retry for idempotent embedding only within the original deadline. Short configurable cooldown after repeated failures avoids cascading cold starts; cancellation and concurrency limits must be enforced.
- Precompute/cache document/tag embeddings by model revision and content/catalog version; invalidate on change/delete. Send query or bounded batches, not the whole corpus each page. Release DB transaction/session resources before remote I/O, then recheck permission/visibility and hydrate results. Reject malformed response or unknown IDs/revision. Do not add a vector DB or distributed queue for MVP without evidence.
- Deployment candidate: separate Render Web Service initially for evaluation (free resources/cold start/monthly workspace quota are limited; benchmark CPU compatibility, model load, peak RSS, warm p50/p95 and concurrent requests). If unsuitable, evaluate VPS + Compose; deployments/configurations are Bình's responsibility. Do not claim either option is deployed before verification.

#### Failure isolation and acceptance

| Failure case | CoreAPI behavior |
| --- | --- |
| AI disabled, unreachable, cold start, timeout, 429/5xx, invalid response | CoreAPI remains healthy; log sanitized failure/degraded metrics, apply per-feature fallback and cooldown |
| Semantic search | Lexical search with the same visibility/filter/pagination contract; no dependence on model |
| Semantic tag suggestions | Lexical + interests + popularity; manual tag selection remains available |
| Personalized feed | Baseline recommendation/ranking and cold-start behavior; ordinary feed remains available |
| AI Draft / Discussion Assistant | Explicit temporary-unavailable behavior (e.g. approved ProblemDetails 503 for AI-only endpoint); preserve draft and manual posting/discussion, never fake AI success |

CoreAPI health must reflect its own health only; never fail startup or core CRUD due to AI availability. Test AI-off, success, slow/timeout, unauthorized/invalid response, down/restart, concurrency and visibility after inference. Verify local integration first; Bình gates activation on staging/production smoke, measured latency/RAM and rollback via feature flags. Preserve API v1 compatibility.

## 5. Key data flows

### Optional AI invocation

```mermaid
sequenceDiagram
  participant FE as Web client
  participant C as CoreAPI
  participant DB as SQL Server
  participant AI as AI Service
  FE->>C: Public API v1 request + user JWT
  C->>DB: Authenticate and fetch permitted minimal candidates/context
  Note over C,DB: Release DB transaction before remote inference
  alt AI enabled and within deadline
    C->>AI: HTTPS JSON + service token
    alt Valid inference
      AI-->>C: Versioned result
      C->>DB: Revalidate visibility and hydrate as needed
      C-->>FE: Public API response
    else AI failed / timed out
      C-->>FE: Baseline result or explicit AI-only unavailable
    end
  else AI disabled / cooldown
    C-->>FE: Baseline result or explicit AI-only unavailable
  end
```


### Authentication (target completion)

```mermaid
sequenceDiagram
  participant FE as Web client
  participant AU as Auth API
  participant DB as SQL Server
  participant W as Outbox Worker
  participant E as Resend
  FE->>AU: Register
  AU->>DB: Persist user and verification event atomically
  AU-->>FE: Registration response, verification required
  W->>DB: Claim event
  W->>E: Send verification email
  FE->>AU: Verify email token
  AU->>DB: Consume token and verify user
  FE->>AU: Login
  AU-->>FE: Session tokens and server-derived state
  FE->>AU: Read current user / onboarding state
```

Current `develop` has register/login/logout, session tokens and password reset, but register auto-verifies and verification/resend routes are stubs. Target behavior must be agreed in Auth issues; token storage/transport, refresh rotation, rate limits, password policy and OAuth security need review. Na implements redirect and live validation based on server state; frontend cannot enforce security by itself.

### Media upload (MD-01 target)

```mermaid
sequenceDiagram
  participant FE as Web client
  participant API as Media API
  participant DB as SQL Server
  participant TMP as R2 uploads
  participant FIN as R2 media
  FE->>API: Create intent
  API->>DB: Persist pending media
  API-->>FE: Signed PUT capability
  FE->>TMP: PUT bytes
  FE->>API: Complete media
  API->>DB: Claim verification lease
  API->>TMP: Bounded GET snapshot
  API->>API: Decode, validate, re-encode
  API->>FIN: Write attempt-specific final key
  API->>DB: Commit ready metadata if lease matches
  API-->>FE: Ready / verifying / failure
  FE->>API: Create or update post with media_id
  API->>DB: Check ownership and attach atomically
```

No transaction remains open across R2 operations. Keep final keys independent of reusable PUT capabilities; handle failed DB commit/orphan cleanup and lease loss. Read via authorized signed GET with TTL policy; not immediate revocation of previously issued capability. See [MD-01 design](https://github.com/zaabinh/SE347-UITConnect/blob/7998ab1cb6d53a46da6472375533009909328e17/docs/MEDIA_R2_DESIGN_vi.md) for the full contract, state machine and accepted thresholds. Four HTTP endpoints and end-to-end integration remain target work, not verified baseline.

### Notification / transaction consistency

Business write (e.g. moderation) and persisted in-app notification commit in one UoW; failures roll back related writes. For email, enqueue durable event in the transaction, then worker claims it, calls provider outside transaction and records acceptance/retry/failure. Provider acceptance is not inbox delivery. At-least-once is the guarantee; idempotency reduces duplicate sends. Realtime notifications later use persisted records as source of truth and REST resync after disconnect. See [BACKEND_TRANSACTIONS.md](../BACKEND_TRANSACTIONS.md) for current implementation and worker behavior.

## 6. Security model and invariants

| Boundary | Required invariant |
| --- | --- |
| Browser → API | Authenticated identity from validated server token; enforce active/profile/verification policy as approved, never trust claimed owner or role |
| Content → feed/share/media | Check visibility of original and shared post; protect pending/rejected/deleted content in all serializers and related reads |
| Upload → ready media | Verify real bytes, type, pixel count and ownership; re-encode bounded input; final key not writable via temporary signed PUT |
| API → SQL Server | Parameterized ORM queries, one coordinated UoW per write use case, migration privileges separate from runtime where configured |
| API/worker → provider | Credentials only on server, limited scopes, bounded timeout, sanitized error/logging, no external I/O held inside write transaction |
| CoreAPI → AI Service | HTTPS + service-token authentication, minimal permission-checked context, no direct AI DB access, bounded deadlines, sanitized logs; independent failure and fallback |
| Deployment | Separate local/staging/prod secrets and R2 bucket scopes; explicit CORS; no runtime schema creation; monitor failures and prepare rollback |

Review policy for email verification and OAuth before activation. Rate limiting, refresh rotation, resource isolation, cleanup leases and realtime auth are requirements/gates where not yet implemented. Do not imply that a design invariant is already enforced by all current routes.

## 7. Architectural decisions and change gates

| Decision | Status |
| --- | --- |
| Modular Monolith + SQL Server + Alembic | Existing baseline; retain |
| REST v1 + single authoritative human-readable API contract | Candidate in API-01; approve and integrate before assuming v1 runtime |
| Durable transactional outbox; separate worker | Existing code; INF-01 hardening and deployment pending |
| R2 two private buckets + public assets | Design approved with changes; implementation/integration pending |
| Feature-based frontend | FE-01 organizes this checkout by feature. FE-03 tracks the UI and API audit separately. |
| Semantic tags using lightweight multilingual embedding + fallback | TG-01 scope; benchmark model/resource constraints; frontend prototype is not semantic backend evidence |
| WebSocket + conditional Redis Pub/Sub | Planned; no direct messaging or online presence scope |
| AI assistant/draft and retrieval | Approved scope in PR #11; implementation/contracts remain subject to review |
| Shared AI Service separate from CoreAPI | Target decision 2026-12-21; independently deployable, HTTPS REST, no DB access, fallback required; implementation/deployment pending |

Record decisions in the relevant existing design/issue/API contract. Do not create an ADR per minor change. If a decision fundamentally alters boundaries, update this overview and corresponding canonical source after review.

## 8. Source map

- [Develop README](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/README.md), [factory](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/backend/app/factory.py), [transactions](../BACKEND_TRANSACTIONS.md), [database schema](../../Database/database.md).
- [API-01 contract candidate](https://github.com/zaabinh/SE347-UITConnect/blob/a28fd49147f4012d03438c1fa33262261425cff1/docs/API_CONTRACT.md), [MD-01 design](https://github.com/zaabinh/SE347-UITConnect/blob/7998ab1cb6d53a46da6472375533009909328e17/docs/MEDIA_R2_DESIGN_vi.md), [TG-01 issue](https://github.com/zaabinh/SE347-UITConnect/issues/9).
- This architecture summary does not replace source inspection, live deployment verification or a full security review.
