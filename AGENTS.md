# UITConnect — Agent Instructions

> Repository: `zaabinh/SE347-UITConnect` | Integration branch: `develop`.
> This file supersedes `AGENTS.MD` on `refactor/api-standard` after review. Keep one root file named `AGENTS.md` (case-sensitive). Do not retain both.

## 1. Start here

Read only the context relevant to the assigned task. Do not preload all documents or the entire repository.

1. Check `git status --short --branch`, current HEAD, task issue, related PRs and intended base branch. Preserve user changes; do not reset or switch branches blindly.
2. Read [Product Context](docs/development/PRODUCT_CONTEXT.md), then the applicable section of [Project Status](docs/development/PROJECT_STATUS.md) and [Roadmap](docs/development/ROADMAP.md).
3. Use [Architecture](docs/development/ARCHITECTURE.md) to find the module and dependency boundary. Read the actual code, call sites and tests before editing.
4. For API work, `docs/API_CONTRACT.md` is the single source of truth, generated from the app's OpenAPI by `backend/scripts/render_api_contract.py`; do not hand-edit it or create other API docs. `docs/openapi/approved-v1.json` is the approved compatibility baseline (approved by Bình); never replace it just to make a breaking PR pass.
5. For verification, select commands from [Testing](docs/development/TESTING.md) and the current branch's CI configuration.

## 2. Task-specific reading map

| Task | Read next |
| --- | --- |
| Backend domain / transaction | `backend/app/modules/<domain>/`, `backend/app/db/`, [BACKEND_TRANSACTIONS](docs/BACKEND_TRANSACTIONS.md) |
| API compatibility | `backend/app/factory.py`, registered routers, schemas, actual consumers, `docs/API_CONTRACT.md`, generated OpenAPI, contract and compatibility tests |
| Frontend | `frontend/app/`, `frontend/components/`, `frontend/lib/`; actual feature modules on target branch; FE-01/03 issues |
| Schema / migration | [Database schema](Database/database.md), [Alembic runbook](backend/alembic/README.md), revisions, ORM models, `.github/workflows/database-migrations.yml` |
| R2 / media | [MD-01 #5](https://github.com/zaabinh/SE347-UITConnect/issues/5), [Media design on feature branch](https://github.com/zaabinh/SE347-UITConnect/blob/feature/cloudflare-r2-media-upload/docs/MEDIA_R2_DESIGN_vi.md), adapter/policy/tests on that branch |
| Auth / email | Auth module, AU-01, INF-01, shared email contract; backend transactions and frontend auth routes |
| Feed / tags / AI | Feed/posts module, TG-01, AI-01 and relevant roadmap gates; model benchmarks and evaluation evidence |
| DevOps | [README](README.md), Dockerfiles, `docker-compose.yml`, `render.yaml`, `.github/workflows/`, `.env.example` |

Use `graphify-out/GRAPH_REPORT.md` and Graphify to navigate dependencies when available; verify findings against code because the graph may be stale. Use Ponytail when available to favor minimal context/changes. Neither tool is a prerequisite; use direct file search/CLI when not available. Do not regenerate graph artifacts automatically.

## 3. Source of truth and decision order

- Explicit approved task/user decision and current issue/PR review define intended scope. A planned item is not automatically an implemented requirement.
- Checked-out source, registered routes, schemas and tests define actual behavior; runtime evidence defines deployment status.
- Approved API contract defines intended public API. If contract and implementation differ, report the discrepancy and fix within the authorized scope; do not silently choose one or create competing contracts.
- Architecture, product context and roadmap provide guidance; project status is a dated snapshot, not a live tracker. Recheck remote state when necessary.
- Do not infer completion from issue checkboxes, a branch name, existing UI, generated docs or a green unit test alone.

## 4. Engineering rules

### General

- Minimize new files and abstractions. Prefer modifying existing code over creating helpers. Reuse existing interfaces and dependencies.
- Do not persist one-off scripts for reading/writing files, rendering documentation or applying simple edits. Use direct CLI commands or temporary scratch files when sufficient. Retain scripts genuinely required for reproducible CI, testing, migration or deployment.
- Avoid speculative infrastructure, unrelated refactoring, overengineering and duplicated implementation. Explain why each new persistent file is needed.
- Keep changes small, scoped, readable and testable. Preserve existing behavior except for the explicit change. Do not create parallel frontend pages or API wrappers just to avoid touching the actual implementation.
- Do not add dependencies, microservices, brokers, framework migrations or new external providers without a demonstrated need and scope approval.

### Backend / data

- Keep the Modular Monolith. Router handles HTTP, application coordinates use case, domain enforces business rules, repository handles persistence. Cross-module work goes through deliberate interfaces, not arbitrary repository imports.
- Use existing Unit of Work; avoid nested UoW, repository commits and prolonged transactions around external I/O. Persist business writes and required durable events atomically.
- Use Alembic for schema changes; never regenerate the frozen baseline or use `create_all` on the production path. Review SQL Server compatibility, FK/index semantics, concurrent writes and rollback. Domain owner writes feature migrations; Bình reviews and deploys.
- Outbox delivery is at-least-once; maintain lease, retry, idempotency and safe logging. Thiện owns email transport/auth logic; Bình owns worker mechanics and operations.

### API / frontend

- Inspect current contract and consumers before changing endpoint, DTO, status, auth, error or pagination. Update approved contract and relevant tests in the same integration change. Do not author a second OpenAPI spec by hand.
- Follow actual backend auth/visibility policy; frontend checks are UX only. Handle loading/error/empty/retry and stale requests. Hide unsupported business actions; don't hide client-only controls merely for lacking an API.
- Never present mock data or placeholder responses as production behavior. Verify whether a demo component is actually mounted before declaring a production bug.
- Coordinate shared files (`app/factory.py`, core schemas, FE API client, Alembic head) with owners. Align API v1 and media/auth/tag work before merging.

### Security

- No secrets, tokens, signed URL query strings or personal data in logs, docs, tests, commits or review outputs. Use environment configuration; do not inspect/print secret files unless necessary and explicitly authorized.
- Backend validates ownership, role, visibility, rate limits and inputs. Do not trust client-provided owner IDs, file MIME/size or UI guard alone.
- No destructive DB commands, real email sending, cloud resource changes or production migration without explicit authorization. Prefer disposable local/test data and mocked providers.

## 5. Ownership and GitHub workflow

See [PRODUCT_CONTEXT.md](docs/development/PRODUCT_CONTEXT.md#5-ownership) for the team map. Work on the requested issue; keep the issue ID in PR description and use the suggested PR name or a clear Conventional Commit title. PR target is `develop` unless the lead specifies otherwise. Do not create issues, push, merge, close, assign or modify remote configuration without authorization.

For PR review: distinguish blocker, major and minor; cite file/line, evidence, impact, proposed fix and merge decision. Do not assert CI passed or a feature works without verification. Check DoD item by item and distinguish local tests, SQL Server integration and staging smoke tests.

## 6. Completion contract

- Summarize what changed and why; list actual commands/tests run and results, including tests not run and why.
- Report open blockers, security/compatibility risks, migrations, environment changes and decisions made without explicit guidance.
- Update the relevant existing docs only when the task changes their source of truth; update `PROJECT_STATUS.md` when requested or when delivering a status/merge snapshot. Avoid repetitive progress logs in multiple files.
- Check final diff for unrelated files, duplicated docs, temporary scripts, secret leakage and unnecessary dependencies. Never claim merge/deployment was completed if it was not.
