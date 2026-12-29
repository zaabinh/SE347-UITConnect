# UITConnect API — Postman

Audited on 2026-12-07 (Asia/Saigon), branch `refactor/api-standard`, HEAD
`a28fd49147f4012d03438c1fa33262261425cff1`. This is the **v1 candidate** on
this branch, not an approved, merged or deployed baseline. The authoritative
human-readable specification remains [API_CONTRACT.md](../docs/API_CONTRACT.md).
Machine-readable schemas come from `create_app().openapi()`.

## Import and local setup

Import `UITConnect.postman_collection.json` and one environment from
`environments/` into Postman. Select **UITConnect - Local**. `base_url` is the
backend origin (`http://localhost:8000`), without `/api/v1`; `frontend_url` is
`http://localhost:3000`. These ports match Compose and the native launcher.
Staging and VPS origins are deliberately blank.

Start a disposable local stack using the existing [README](../README.md) and
[Alembic runbook](../backend/alembic/README.md):

```sh
docker compose config --quiet
docker compose up -d --build
```

Or, from `backend/`, use the project's Python environment and local SQL Server
configuration, prepare the local database with `python -m scripts.setup_local_db
--wait 90`, then run `python -m app`. The API never creates its schema at startup.
Do not point these test workflows at a shared or production database.

Seed an admin **in the disposable database** with the existing
`python -m scripts.seed_admin` command. Supply your own `SEED_ADMIN_EMAIL`,
`SEED_ADMIN_USERNAME`, `SEED_ADMIN_PASSWORD` through local configuration. The
seeder reuses an existing admin; it does not reset that account's password.
Set matching `admin_email` and `admin_password` in Postman's local environment.
These values are empty in every checked-in export.

## What to run

- **00 - System & Health:** root, health and framework OpenAPI smoke, no login.
- **01–12:** the complete domain catalog, **79 unique REST operations** including
  the two system operations. Catalog requests outside 00 skip unless
  `run_catalog=true`. Select individual requests after supplying their resource
  prerequisites; catalog order is a reference, not an integration workflow.
- **90 - Integration Scenarios:** run A through F in order. A creates unique
  user/peer accounts and random passwords, completes both profiles, logs in a
  separately seeded admin, and keeps all three token pairs separate. B creates
  a tag and pending post, edits it, then gets admin approval. C exercises
  memberships, comment/reply, share and follow. D checks reports, comment
  moderation, ban/unban and restored access. E checks search, tag filtering,
  pagination and recommendation APIs. F finds an actual peer interaction
  notification for this run's post, marks it read, then deletes it.
- **91 - Negative & Authorization Regression:** run after A–F. Covers missing,
  invalid and optionally expired JWT, wrong credentials, missing fields, invalid
  bodies/paths/query, absent resources, ownership/admin violations, duplicates,
  conflicting moderation, invalid reason and self-follow. The invalid action on
  a pending report is checked inside D before its terminal moderation.
- **99 - Cleanup & Logout:** run last. Deletes only captured posts/share/tag;
  admin deletes posts with comments. Verifies deletion and rejected refresh
  after logout, then logs out peer/admin. Logout revokes the session, so its access
  JWT is rejected as well.

For an ordinary full collection run leave `run_catalog=false`. This runs 00,
90, 91 and 99, with explicitly gated requests skipped. Running A alone leaves
sessions for the following scenarios; run 99 to finish the complete lifecycle.
Running B–F individually requires the resources created by earlier scenarios.
Read each request's description for operation, auth, parameters, expected
status, side effects and retry semantics.

Newman, from the repository root:

```sh
npx newman@6.2.1 run postman/UITConnect.postman_collection.json \
  -e /path/to/private-local-environment.json

# Read-only smoke, using the checked-in empty-credential environment:
npx newman@6.2.1 run postman/UITConnect.postman_collection.json \
  -e postman/environments/Local.postman_environment.json \
  --folder "00 - System & Health"

# One scenario after its prerequisites have been prepared:
npx newman@6.2.1 run postman/UITConnect.postman_collection.json \
  -e /path/to/private-local-environment.json \
  --folder "E - Content Discovery"
```

Use private environment files outside tracked exports. For multiple CLI runs,
keep runtime variables in that private environment (Newman's
`--export-environment` can persist them locally). Avoid credentials in command
arguments, console logs, shared JSON reporters or committed exports. Runner
scripts do not print tokens or response bodies. Request failures should be
inspected locally because runner tools may include request/response data.

## Variables and opt-in requests

Only local origins and the three `false` execution flags have checked-in values.
Credentials, tokens, resource IDs, filenames and remote origins are blank.

| Variables | Configuration |
| --- | --- |
| `base_url`, `frontend_url` | API and frontend origins; set both for Staging/VPS yourself |
| `admin_email`, `admin_password` | Existing isolated local admin credentials; required for the complete run |
| `run_id`, `user_*`, `peer_*` | Scenario A creates unique accounts and credentials at runtime; catalog-only login can use manually configured test accounts |
| `access_token`, `refresh_token`, `peer_*_token`, `admin_*_token` | Captured separately by login; every refresh returns a new refresh token, which replaces the old one; cleanup clears token variables |
| `user_id`, `target_user_id`, `target_username` | Captured from completed profiles; peer is the target for follow/ban |
| `post_id`, `shared_post_id`, `comment_id`, `reply_id`, `tag_id`, `tag_name`, `report_id`, `comment_report_id`, `notification_id` | Captured from created resources or this run's notification; no arbitrary first notification is deleted |
| `run_catalog` | `true` explicitly enables the unordered domain catalog; use individual requests |
| `run_external`, `code`, `verification_token`, `reset_token`, `new_password` | Enables manual OAuth/email verification/reset, change-password and AI Draft requests. Supply valid provider configuration server-side and a fresh code/token. OAuth redirects are not followed. Never run real email delivery without separate authorization |
| `run_media`, `image_file` | Enables media requests. For the legacy multipart upload, use an absolute JPEG/PNG path and configure Postman's file access. Match the part Content-Type to the image. |
| `run_catalog`, `run_media`, `media_id` | Enable both flags for the four private R2 cover operations. Use a test account and development buckets. Match the intent to the file and set `media_id` from your own intent. PUT the raw file to the signed URL with the specified Content-Type and no API credentials before completion. Never save signed URLs. |
| `run_media_delete` | Also enable this flag to delete your own unattached test cover. |
| `uploaded_image_url` | Captured upload URL. Local filesystem files have no delete operation; dispose of this test storage separately |
| `session_id` | Captured by `auth_list_sessions` from a session other than the current one; used by `auth_revoke_session` |
| `expired_access_token` | Optional genuinely expired access JWT; never put a JWT signing secret in Postman |

No automatic background refresh hides 401s. The audit did not test rate limits.
Auth endpoints, AI requests and media upload intents return 429 when their limits
are exceeded.

Accounts must verify their email before login, so A02 and A09 return 403 until
the accounts from A01 and A08 are verified. In the disposable test database, run
`UPDATE users SET is_verified = 1 WHERE email LIKE 'pm[_]%@example.com'` after
each of the two requests. Forgot-password queues an outbox event
and returns 202, which is not evidence of delivery. Keep the outbox worker off
for ordinary API regression. Actual Resend/OAuth and private R2 integration need
their own authorized environment and are not covered by a successful local run.

Accounts, remaining notifications, reports, comments and audit records cannot
all be removed through current APIs. Cleanup does not invent missing deletion
endpoints or delete unrelated data. Prefer a disposable test database lifecycle;
there is no database reset command in this collection.

## Coverage and observed verification

The numbers below are from an earlier audit of 63 operations. They were not
measured again after the media, tag, auth and notification preference changes; the catalog now has 79.

| Catalog domain | Unique REST operations | HTTP exercised in this audit |
| --- | ---: | ---: |
| System | 2 | 2 |
| Authentication | 15 | 5 |
| Users & Profiles | 8 | 8 |
| Posts | 6 | 6 |
| Tags | 2 | 2 |
| Comments | 7 | 3 |
| Social Interactions | 7 | 7 |
| Feed & Search | 1 | 1 |
| Recommendations | 6 | 6 |
| Media | 5 | 1 |
| Notifications | 7 | 3 |
| Moderation & Admin | 12 | 12 |
| AI | 1 | 0 |
| **Total** | **79** | **56** |

The collection has **170 requests**: catalog plus workflow/negative/cleanup
variants and one framework `/openapi.json` request (not a REST operation).

### Historical audit before AI and R2

Schema validation against Postman's official v2.1 JSON Schema passed. Backend
final regression: 390 passed, 0 failed/skipped (40 warnings). Frontend API
consumer tests: 14 passed, 0 failed/skipped; lint: 0 errors / 4 warnings;
production build: passed.

Actual Newman 6.2.1 verification used the existing `http_api` fixture from
`backend/tests/test_api_security_v1.py`, production factory/routers and real JWT
dependencies, served over loopback HTTP by Uvicorn. Only the database transport
was substituted with the fixture's disposable SQLite database. A random local
admin password, expired JWT and tiny PNG existed only in ignored temporary
runtime data. No permanent server harness, generator or alternate app was added.

The final run sent **95 HTTP requests**, with **443 assertions passed, 0 failed**.
Sixty unordered catalog requests were not sent (`run_catalog=false`); they are
not test passes. Filesystem media and expired-JWT checks were explicitly enabled
for this audit. With those opt-ins absent the ordinary full run sends 93
requests. Two successive complete runs created different users/resources and
completed cleanup, demonstrating repeatability on the isolated fixture.

The audit predates AI and the four private R2 operations. Newman also skipped
Google login/callback, verification and resend stubs, forgot-password and
reset-password. Backend tests cover their
local/mock contracts; live provider delivery and OAuth remain unverified.
SQLite proves these HTTP workflows, not SQL Server dialect, migrations, locks,
collation or concurrent deployment behavior. Docker daemon was unavailable;
Compose startup, SQL Server migration state and remote deployment were not run.

## Keep the collection aligned

From `backend/`, using the project's configured isolated test environment:

```sh
python -m scripts.install_oasdiff
python -m pytest -q
python -m scripts.check_api_contract --check-docs --export ../.tmp/openapi-current.json
python -m scripts.api_baseline --verify
python -m scripts.check_api_compatibility --candidate ../docs/openapi/candidate-v1.json --current ../.tmp/openapi-current.json
```

The last command is an exploratory **candidate** comparison. Approved-baseline
CI additionally requires an externally trusted `API_CONTRACT_BASELINE_COMMIT`
containing approved snapshot/metadata; these candidate files do not satisfy it.
Do not overwrite or approve a baseline just to make checks pass.

`backend/tests/test_postman_collection.py` compares every catalog operation,
method/path, auth and success status with the generated runtime OpenAPI and
checks empty environment exports and integration opt-ins. When a reviewed API
changes, update the existing contract through its renderer, catalog request,
embedded response definitions and affected workflow assertions together, then
validate the v2.1 schema and rerun Newman. Do not author another OpenAPI spec or
retain a one-off collection generator.

For Staging/VPS, import the corresponding empty environment, configure origins
and dedicated test accounts locally, and run read-only smoke first. Those
environment exports provision no infrastructure and deploy nothing. Deployment
and feature blockers are recorded in
[PROJECT_STATUS.md](../docs/development/PROJECT_STATUS.md).
