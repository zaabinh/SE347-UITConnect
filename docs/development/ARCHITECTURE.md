# UITConnect V2 — Architecture

> Baseline verified from `develop` at `12fafeaccdf74ca82111d201dc7acc4eb19ee5be`; checked 2026-12-07. Target diagrams include planned components, not deployment evidence. This is a concise architectural map, not a replacement for the API contract, database schema, migration runbook or media design.

Read [PRODUCT_CONTEXT.md](PRODUCT_CONTEXT.md) for product intent, [PROJECT_STATUS.md](PROJECT_STATUS.md) for branch state, [ROADMAP.md](ROADMAP.md) for sequencing. Team ownership is defined in Product Context.

## 1. Architectural drivers and boundaries

- Student forum with personalized discovery, community interactions and moderation; prioritize correct permissions and a working end-to-end experience over speculative scale.
- Small student team with parallel feature development; stable module and API boundaries reduce conflicts.
- SQL Server as authoritative persistent application store; object storage for media in the target architecture.
- Keep one modular backend deployment and one web client. Workers may be separate processes sharing the backend image and DB without implying microservices.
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
- Deployment/migrations: `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, `render.yaml`, `.github/workflows/`. See README and [Alembic runbook](../backend/alembic/README.md).

### Frontend modules (FE-01)

Paths below are relative to `frontend/`. The 20 App Router pages select a screen and keep route configuration in `app/`. The root layout mounts the language and toast providers and post storage cleanup. Both `/create` and `/post/create` select the same screen. `/tags/[slug]` and `/feed` reuse the feed screen and list. See the [FE-03 UI audit](FE03_UI_AUDIT.md) for action availability and access rules.

| Previous location | Owner and entry points | State and dependencies |
| --- | --- | --- |
| `app/page.tsx`, `components/landing/` | `features/landing/` | Landing selects the login or registration form by dynamic import from auth. |
| Auth pages, `components/auth/`, `lib/authRedirect.ts`, `lib/useAuthGuard.ts` | `features/auth/` | Login, registration, password recovery and callback screens own form and redirect state. The verification page explains that verification is disabled. The guard checks the session and supports retry. |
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
  F -->|REST v1| API[FastAPI modular monolith]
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
| AI (planned) | Approved AI use cases, retrieval/model gateway/evaluation | Access permitted data through explicit interfaces; no bypass of content visibility |

Shared infrastructure: `app/core/config.py`, `security.py`, `exceptions.py`, `schemas.py`, `lifespan.py`; `app/db/session.py`, `repository.py`, `uow.py`, `outbox.py`. Inspect actual imports before changing shared boundaries. The API-01 candidate adds media module with legacy filesystem upload; it is not the same as fully integrated R2.

## 5. Key data flows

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

Business write (e.g. moderation) and persisted in-app notification commit in one UoW; failures roll back related writes. For email, enqueue durable event in the transaction, then worker claims it, calls provider outside transaction and records acceptance/retry/failure. Provider acceptance is not inbox delivery. At-least-once is the guarantee; idempotency reduces duplicate sends. Realtime notifications later use persisted records as source of truth and REST resync after disconnect. See [BACKEND_TRANSACTIONS.md](BACKEND_TRANSACTIONS.md) for current implementation and worker behavior.

## 6. Security model and invariants

| Boundary | Required invariant |
| --- | --- |
| Browser → API | Authenticated identity from validated server token; enforce active/profile/verification policy as approved, never trust claimed owner or role |
| Content → feed/share/media | Check visibility of original and shared post; protect pending/rejected/deleted content in all serializers and related reads |
| Upload → ready media | Verify real bytes, type, pixel count and ownership; re-encode bounded input; final key not writable via temporary signed PUT |
| API → SQL Server | Parameterized ORM queries, one coordinated UoW per write use case, migration privileges separate from runtime where configured |
| API/worker → provider | Credentials only on server, limited scopes, bounded timeout, sanitized error/logging, no external I/O held inside write transaction |
| AI → application data | Restrict retrieval by user visibility; cite provenance where relevant; no indiscriminate model context or logged drafts |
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
| AI assistant/draft and retrieval | Proposed; use cases/contracts must be approved |

Record decisions in the relevant existing design/issue/API contract. Do not create an ADR per minor change. If a decision fundamentally alters boundaries, update this overview and corresponding canonical source after review.

## 8. Source map

- [Develop README](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/README.md), [factory](https://github.com/zaabinh/SE347-UITConnect/blob/12fafeaccdf74ca82111d201dc7acc4eb19ee5be/backend/app/factory.py), [transactions](BACKEND_TRANSACTIONS.md), [database schema](../Database/database.md).
- [API-01 contract candidate](https://github.com/zaabinh/SE347-UITConnect/blob/a28fd49147f4012d03438c1fa33262261425cff1/docs/API_CONTRACT.md), [MD-01 design](https://github.com/zaabinh/SE347-UITConnect/blob/7998ab1cb6d53a46da6472375533009909328e17/docs/MEDIA_R2_DESIGN_vi.md), [TG-01 issue](https://github.com/zaabinh/SE347-UITConnect/issues/9).
- This architecture summary does not replace source inspection, live deployment verification or a full security review.
