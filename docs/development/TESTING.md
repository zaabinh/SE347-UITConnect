# UITConnect V2 — Testing & Quality Gates

> Snapshot: 2026-12-07, `develop` at `12fafeaccdf74ca82111d201dc7acc4eb19ee5be`. This document defines verification procedures and proposed release gates; it is not a report that tests have passed. Branch-specific commands and toolchains must be checked before running.

Sources: [CI workflow](../.github/workflows/ci.yml), [migration workflow](../.github/workflows/database-migrations.yml), [README](../README.md), [Alembic runbook](../backend/alembic/README.md), [transactions](BACKEND_TRANSACTIONS.md). Current evidence belongs in [PROJECT_STATUS.md](PROJECT_STATUS.md) or PR descriptions; no duplicate test-status log here.

## 1. Test strategy

| Level | Purpose | Current mechanism / target |
| --- | --- | --- |
| Unit / domain | Business rules, input validation, ranking, state transitions | Backend pytest; frontend pure logic tests where present on feature branch |
| Application / transaction | Use-case atomicity, permissions, failure recovery | Existing backend transaction tests, often disposable SQLite DB |
| SQL Server integration | SQL dialect, constraints, DDL, lock behavior, Alembic | `scripts.verify_migrations` in isolated SQL Server; feature-specific DB tests required |
| API contract | Routes, DTOs, statuses, auth, consumers, breaking changes | `tests/api_routes.json` baseline; additional v1 compatibility tests on API-01 branch |
| Frontend build / regression | TS/JS integration, lint, production build, UI behavior | CI lint/build; browser smoke checklist; automated E2E expansion proposed, not installed on develop |
| End-to-end / staging | Actual API + DB + frontend + authorized providers | Manual/scripted smoke for core flows; R2/Resend integration and performance evidence pending |

Do not substitute SQLite for SQL Server when behavior depends on `UNIQUEIDENTIFIER`, filtered indexes, locking, collation, migration DDL or dialect-specific queries. A passing mock is not proof that a live provider is configured or usable.

## 2. Reproduce the baseline locally

Use Python 3.12 and Node.js 20 as pinned in current CI; inspect branch dependencies first. Run from the repo root unless specified.

```bash
# Validate Compose without printing secrets.
docker compose config --quiet
# Start disposable/local development stack (not shared production data).
docker compose up -d --build
```

Local frontend: `http://localhost:3000`; backend docs: `http://localhost:8000/docs`; health: `http://localhost:8000/health`. Configure local env using the existing examples, never real production secrets. Compose initializes local DB via the dedicated setup command; backend does not create schema on startup.

Backend from `backend/`, in an isolated virtual environment:

```bash
pip install -e '.[dev]'
python -m scripts.install_oasdiff
python -m pytest -q
```

Run a targeted test before full suite, e.g. `python -m pytest -q tests/test_auth_transactions.py`. Select files on the checked-out branch. Do not commit local env, caches or ad hoc helper scripts.

**Optional local semantic search.** In `backend/`, install `pip install -e '.[dev,semantic]'`.
Place `tokenizer.json` and `onnx/model_qint8_avx512_vnni.onnx` from the
[pinned multilingual MiniLM revision](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/tree/e8f8c211226b894fcb81acc59f3b34ba3efd5f42)
side by side in `.tmp/mini/`. Set `SEMANTIC_SEARCH_ENABLED=true` in development or test.
For Docker, pass the backend build argument `INSTALL_SEMANTIC=true`, mount
`./backend/.tmp/mini:/models/minilm:ro` and set `SEMANTIC_MODEL_DIR=/models/minilm` and the flag
in the backend service environment. Keep the override and model files local.

Use For You with Latest selected. Try a translated title, a Vietnamese phrase without accents,
a tag filter and a second page. Verify hidden content stays excluded. Repeat without model files
to check SQL fallback. Only the latest 200 eligible posts plus up to 200 SQL matches are
considered, with at most 200 results. Model input is capped at 64 chunks per post.
For the offline benchmark install `psutil`, set `SEARCH_PROFILE=mini` and `SEARCH_MODEL` to the
ONNX file path, then run `python -m pytest -q -s tests/benchmark_semantic_search.py`.

Frontend from `frontend/`:

```bash
npm ci
npm run lint
npm run build
```

These are configured CI commands. `npm run build` checks production compilation; optionally run `npx --no-install tsc --noEmit` when the installed toolchain supports it. `develop` does not declare a general `npm test` script; do not assume one exists or install new test dependencies merely for a status check. If lint/build fails, report actual error and distinguish pre-existing failures from regressions.

## 3. Existing CI and database verification

The backend image installs wheels with verified hashes. After changing dependencies, refresh the CI lock first, then regenerate the Docker locks from `backend/` with Python 3.12 and uv. The runtime lock uses the same versions as CI and excludes test tools. The optional lock resolves the `semantic` extra against those runtime versions.

```sh
uv pip compile pyproject.toml -c requirements-ci.txt --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --only-binary :all: --generate-hashes --no-header --no-annotate --quiet -o requirements-runtime.txt
python -c "import tomllib; print(*tomllib.load(open('pyproject.toml','rb'))['project']['optional-dependencies']['semantic'], sep='\n')" | uv pip compile - -c requirements-runtime.txt --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --only-binary :all: --generate-hashes --no-header --no-annotate --quiet -o requirements-semantic.txt
docker build -t uitconnect-backend:check .
docker build --build-arg INSTALL_SEMANTIC=true -t uitconnect-backend:check-semantic .
```

On `refactor/api-standard`, backend CI installs `backend/requirements-ci.txt` with `--only-binary :all: --require-hashes`. This Python 3.12/Linux lock includes runtime and test dependencies; modules run directly from the backend checkout. Regenerate intentionally from `backend/` with `uv pip compile pyproject.toml --extra dev --python-version 3.12 --python-platform x86_64-unknown-linux-gnu --generate-hashes --no-header --no-annotate --quiet -o requirements-ci.txt`, then review version changes and run CI. Frontend CI uses `npm ci`, dependency audit, `npm run typecheck`, lint, contract tests and build.

`python -m scripts.check_api_contract --export <path>` creates a new `.json` file inside the repository or system/runner temporary directory. Existing files are rejected; choose a fresh output path for repeated exports. This limits accidental overwrites and traversal through CLI arguments.

GitHub Actions `ci.yml` runs on pushes and PRs: backend dependency install/pytest, Docker image build, SQL Server migration verification in a disposable database, default-entrypoint container health smoke; frontend npm ci/lint/build. The health smoke uses SQLite and does not establish real SQL Server/provider connectivity. Verify actual workflow results for the PR/commit rather than claiming success from the YAML.

Database commands (from `backend/`):

```bash
python -m scripts.migrate status
python -m alembic check
python -m scripts.verify_migrations
```

Use a permitted test SQL Server environment for `verify_migrations`, which creates/removes a disposable verification database per runbook. Do not point it at production without explicit approval; do not run destructive commands or force stamp. For a local disposable application database, `python -m scripts.setup_local_db --wait 90` prepares schema. For shared environments, Bình runs reviewed migrations via the manual workflow **before deploying code requiring the schema**. Schema revisions and backfills need SQL Server evidence; destructive contract requires approved opt-in and verified compatibility. Read the runbook for exact commands/guards.

API v1 tests on `refactor/api-standard`: `tests/test_api_contract.py`, `tests/test_api_compatibility.py`, `tests/test_api_security_v1.py`, `tests/test_frontend_api_inventory.py` and related fixtures. These are branch-specific, not merged baseline. Reuse them when integrating; don't create duplicate one-off comparison scripts. Generated OpenAPI and approved human-readable contract must agree; test old/new consumers where cutover is required.

## 4. Regression matrix by domain

| Area | Required cases before acceptance |
| --- | --- |
| Auth / onboarding | Duplicate register, valid/expired/used verify token, resend cooldown, reset token replay/expiry, password policy server/FE consistency, refresh rotation/reuse/logout, banned users, OAuth callback safety, correct redirects and profile completion |
| Posts / comments | Create/edit/delete, ownership, nested replies, invalid parent, visibility, moderation transitions, rollback on partial failure, like/bookmark idempotency according to approved API |
| Share / moderation | Original active → restricted/deleted; cover and copied text cannot leak if policy forbids access; admin rights, report resolution and notification/audit atomicity |
| Feed / search | Stable ordering and tie-break, no duplicates/missing pages in fixed dataset, tag filters, Vietnamese/Unicode, empty input, visibility, query/index performance, cold start |
| Frontend / mock cleanup | Actual consumer paths, auth guards, loading/error/empty, no inert actions/fake success, supported controls retained, responsive create/edit/feed/profile/dashboard, refresh/back-forward URL state |
| Tag suggestions | Existing tags only, content relevance vs interests, stale/debounced requests, timeout and deterministic fallback, manual selection and moderation, cache invalidation, multilingual evaluation and CPU/RAM benchmark |
| Notifications / email | Correct recipient/event/channel, atomic in-app records, retry/idempotency, HTML/text render and safe escaping, no sensitive logs, prefs and essential security emails, reconnect/resync when realtime implemented |
| R2 media | Unauthorized intent/complete/read/delete, actual file validation, byte/pixel/frame limits, expired PUT, reuse cannot change verified final object, concurrent complete/lease loss, failed DB commit/orphan, visibility, GET refresh, cleanup and migration |
| AI (when approved) | Permission-aware retrieval, content provenance, prompt input limits, unavailable model, no draft/private data leakage, relevance/quality and latency/cost evaluation |

Not every feature exists on baseline. Tests for planned features are acceptance criteria, not current passes. Use only authorized test accounts and data. Run live Resend tests with controlled recipients, approved sender and safe secrets; do not send mail to arbitrary real users.

### Important current test sources

- `backend/tests/test_auth_transactions.py`, `test_auth_settings.py`, `test_config.py`.
- `test_posts_transactions.py`, `test_comments_transactions.py`, `test_users_transactions.py`, `test_moderation_transactions.py`, `test_notifications.py`, `test_report_service.py`, `test_report_schema.py`.
- `test_db_transactions.py`, `test_transaction_architecture.py`, `test_migrations.py`, `test_feed_upload_api.py`, `test_app.py`, `test_entrypoint.py`.
- On MD-01 branch: `test_media_primitives.py`, `test_media_migration.py`, existing `scripts/benchmark_media.py`; use actual branch revision and documented flags. Offline SDK/DDL/SQLite cases do not replace live R2/SQL Server smoke.
- On `NhatAnh` branch: smart-tag tests and implementation notes. The reported Node test uses `--experimental-strip-types`, which may require a newer Node version than baseline CI; verify compatibility before integrating instead of silently changing CI toolchain.

## 5. Staging smoke checklist (target gate)

Before running, Bình confirms staging DB, allowed origins, secrets, worker and private R2 bucket scopes; avoid exposing credentials in screenshots or logs. Test cases corresponding to not-yet-implemented features stay pending.

- [ ] Verify actual deployed commit, migration revision and API health; confirm FE calls correct API base/version.
- [ ] Register → verify → login → complete profile; test invalid/expired tokens, refresh, logout and rate limits once implemented.
- [ ] Upload real JPEG/PNG → complete → create post → approve; test invalid image, too-large content, unauthorized reads, signed URL expiry/refresh, update/remove cover and share visibility.
- [ ] Feed/search/tag discovery with pagination; create/comment/like/bookmark/follow/share; verify corresponding notifications for intended recipients.
- [ ] Review pending/rejected/deleted content as owner, ordinary user and admin; check no leakage via feed, share or media access.
- [ ] Verify email with approved test recipient and worker processing; distinguish provider acceptance from inbox delivery; simulate provider failure safely.
- [ ] Verify settings/preferences and realtime reconnect/resync if within release scope.
- [ ] Restart/redeploy to confirm persistent DB/R2 state and worker recovery; confirm no local-file dependency after storage cutover.
- [ ] Record commit, environment, tester, test data, expected/actual result, sanitized evidence and blockers in PR/issue.

## 6. Performance, reliability and security gates

Do not invent latency targets. Measure baseline on representative data and actual deployment tier, then agree budgets before claiming optimization. For R2 verification use the approved 8M-pixel starting cap (up to 4096 per dimension, 5 MiB compressed), concurrency/resource controls and benchmark before raising to 16M. Measure cold/warm p50/p95 latency, peak process memory, CPU, throughput and failures for near-limit image and concurrent cases; note instance plan, file type and input distribution. For semantic tag suggestion measure model load, warm latency, memory, concurrent requests, fallback behavior and relevance in Vietnamese/English. For feed/search inspect SQL Server execution plans and realistic cardinality, not just SQLite timings.

Security review includes authorization/IDOR, OAuth/token transport, password/reset lifecycle, rate limits, media upload abuse and capability expiry, CORS, secret redaction, SSRF-safe legacy migration, dependency audit and failed-event retention. Availability review includes stale leases, DB/provider downtime, retries, rollback, backups and recovery. Do not perform stress/security tests on shared production without explicit authorization.

## 7. PR acceptance and evidence template

Use the issue-specific DoD first. Minimum checks: scope/diff review, targeted tests, relevant full suites and CI, API/consumer compatibility, SQL Server migration test when schema changes, manual staging proof for live-provider flows. Report skipped tests explicitly. Block merge for unresolved security/data correctness/contract regressions or required checks failing; distinguish minor style findings. Merge/deploy requires the lead's approval.

```text
Issue / PR:
Base and tested commit:
Environment (local / SQL Server test / staging):
Commands run and exact result:
DoD items verified / pending:
API, schema, env changes:
Manual smoke evidence:
Known failures, skipped checks, limitations:
Review decision / remaining blockers:
```

Historical results are recorded with their original source in PROJECT_STATUS; do not promote them to a new pass. No CI, benchmark, migration or live smoke was executed merely to author this document.
