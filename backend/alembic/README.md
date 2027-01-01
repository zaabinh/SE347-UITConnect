# Versioned SQL Server schema

Run commands from `backend/`, using the target environment's settings. The API
launcher never runs migrations. A dedicated deployment process runs them before
application deployment. Use a migration database user with DDL privileges, separate
from the application's runtime user.

Run `python -m alembic heads` for the current head. Apply migrations before
deploying the API and its separate worker; see
[the transaction runbook](../../docs/BACKEND_TRANSACTIONS.md).

`20261227_07` replaces clear-text refresh, reset and verification tokens with
SHA-256 digests in place. The new API still accepts the tokens users hold. The
old API cannot read digests, so run it immediately before the new API replaces
the old one. It cannot be reversed: after a rollback, users must log in again.
`verify` and `adopt` below compare the **baseline** for initial adoption only;
they are not head-schema verification commands after applying later revisions.

## Verified baseline

Revision `20261119_01` was captured from the live SQL Server catalogs on 2026-11-19:
16 application tables, 46 indexes (including primary-key indexes), 31 foreign keys,
and no CHECK constraints, views, triggers or routines. The example SQL file has
constraints that do not exist in that database; it is not the baseline source.

- `baseline_schema.json`: catalog metadata only, no application rows or credentials.
- `baseline.sql`: frozen, forward-only creation DDL derived from that catalog.
- `versions/20261119_01_baseline.py`: executes those statements on an empty database.
- Checksums in `scripts/migration_policy.py` detect accidental artifact edits.

Do not regenerate this revision from current ORM classes. Future changes belong in
new revisions. Snapshot comparison includes column types, nullability, collation,
defaults, identity configuration, index keys/options, foreign keys and trust state.
Unrepresented SQL Server features require manual DDL review before baselining.

## Existing database adoption

```powershell
python -m scripts.migrate inventory --output .tmp/schema-inventory.json
python -m scripts.migrate verify
python -m scripts.migrate adopt
python -m scripts.migrate status
```

`adopt` verifies the actual catalog and stamps **the explicit baseline revision**.
It does not execute baseline CREATE statements or touch application rows. The
normal `alembic stamp 20261119_01` path also verifies equivalence in the migration
transaction and rolls back if it differs. Stamping arbitrary revisions or offline
stamping is refused. A database with drift must be investigated, not force-stamped.

The configured database was adopted and verified without backup, as explicitly
requested. See `BASELINE_VERIFICATION.md` for the validation performed.

## Empty database and deploy step

```powershell
# The database already exists and is empty:
python -m scripts.migrate upgrade

# Local convenience: create the database if absent, then run Alembic:
python -m scripts.setup_local_db --wait 90

# Confirm ORM metadata has no unintended differences:
python -m alembic check
```

Schema creation is entirely versioned. Use `python -m scripts.migrate upgrade`
to apply Alembic revisions. The legacy initialization and upgrade commands,
destructive `--reset`, ORM `create_all`, and raw SQL upgrade runner are removed.
Historical SQL files are references and must not be executed on a versioned DB.
An empty target must use the baseline's `SQL_Latin1_General_CP1_CI_AS` database
collation. The local setup helper uses that collation when creating a database;
it never changes the collation of an existing database.

Every online migration holds a database-scoped SQL Server `sp_getapplock` for its
transaction. A concurrent migrator fails fast. DDL and revision metadata share the
transaction; scripts must not open independent transactions or change NOCOUNT.
Baseline downgrade is deliberately disabled because it would destroy the schema.

## Expand, backfill, contract

1. **Expand** in one release: add nullable columns, new tables or non-unique indexes.
   Keep old columns and old behavior usable. Deploy compatible application code,
   using dual writes/fallback reads where the feature requires them.
2. **Backfill** as a separate bounded, idempotent job with checkpoints. Verify
   remaining rows and consistency; do not hold a schema migration transaction for
   a large data backfill.
3. Switch reads, verify behavior and retire all old web/background workers. Keep
   the expand schema through the application's rollback window.
4. **Contract** in a later release: remove old columns/paths or enforce restrictive
   constraints only after the previous conditions are verified.

```powershell
python -m scripts.migrate revision --phase expand --autogenerate -m "add nullable field"
# Review and apply the specific expand revision, not a later contract head:
python -m scripts.migrate upgrade <expand_revision>

# After compatible code rollout, backfill and retirement of old workers:
python -m scripts.migrate revision --phase contract -m "remove retired field"
python -m scripts.migrate upgrade <contract_revision> --allow-contract
```

New revision templates call `require_phase()` before operations. Contract revisions
and destructive downgrades require an explicit opt-in (`--allow-contract`, or
`alembic -x allow_contract=true ...`). This flag is an operator assertion, not proof
that backfill or worker retirement happened. Autogenerate rejects destructive,
restrictive or raw-SQL operations in the expand phase. Handwritten migrations still
need review; additive DDL is not a promise of lock-free/zero-downtime execution.

## CI and release workflow

### Azure SQL access from GitHub Actions

The `Database migrations` workflow allows the current runner's public IPv4
address for that job only. It signs in to Azure with OIDC, creates a single-IP
firewall rule named `gha-migration-<run_id>-<run_attempt>`, waits for connectivity,
and runs the requested migration once. Only firewall error `40615` is retried;
configuration, authentication and migration failures stop the job. An `always()`
cleanup step removes the temporary rule, including after a failed creation attempt.
If a runner is forcibly terminated or Azure cleanup fails, remove that exact rule
manually from the SQL server's Networking page. Rerunning a job can change its IP;
the next attempt creates its own rule rather than reusing an old IP.

Configure OIDC once for each GitHub environment that will run migrations:

1. In Azure Portal, open **Microsoft Entra ID > App registrations > New registration**.
   Create a single-tenant app such as `uitconnect-github-migrations`; no redirect URI
   or client secret is needed. Record its Application (client) ID and Directory
   (tenant) ID. Obtain the Subscription ID from the SQL server's Overview page.
2. In the app's **Certificates & secrets > Federated credentials > Add credential**,
   select **GitHub Actions deploying Azure resources**. Use organization `zaabinh`,
   repository `SE347-UITConnect`, entity type **Environment**, and environment
   `production`. If the form asks for numeric IDs, Organization/owner ID is
   `181373835` and Repository ID is `1456986067` (GitHub IDs, not Azure IDs).
   Match the repository's current OIDC subject format: the immutable form is
   `repo:zaabinh@181373835/SE347-UITConnect@1456986067:environment:production`;
   repositories still using the legacy format emit
   `repo:zaabinh/SE347-UITConnect:environment:production`. Confirm the current
   format in the repository's OIDC settings rather than assuming the legacy form.
   Use issuer `https://token.actions.githubusercontent.com` and audience
   `api://AzureADTokenExchange`. Add a separate credential for `staging` if needed.
3. On the target SQL **server** (not the database), open **Access control (IAM)**
   and assign the app **SQL Security Manager** at that server's scope. This built-in
   role includes firewall management; it does not grant SQL data access. A custom
   role limited to server read and firewall rule read/write/delete can narrow access
   further. Keep the separate migration SQL login's required DDL permissions.
4. In GitHub **Settings > Environments > production**, configure the following.
   Restrict deployment branches to the reviewed integration/release branches;
   an environment OIDC subject identifies the environment, not a specific branch.

| Location | Name | Value |
| --- | --- | --- |
| Environment secret | `AZURE_CLIENT_ID` | App registration's Application (client) ID |
| Environment secret | `AZURE_TENANT_ID` | Directory (tenant) ID |
| Environment secret | `AZURE_SUBSCRIPTION_ID` | SQL server's Subscription ID |
| Environment variable | `AZURE_RESOURCE_GROUP` | Resource group containing the SQL server |
| Environment variable | `AZURE_SQL_SERVER` | Logical server name, e.g. `uitconnect`, without `.database.windows.net` |
| Environment secret | `DATABASE_URL` | SQLAlchemy URL for the target database using a migration login |
| Environment secret | `JWT_SECRET_KEY` | Non-placeholder secret of at least 32 characters |
| Environment secret | `FRONTEND_URL` | Frontend URL for this environment |
| Environment secret | `CORS_ALLOWED_ORIGINS` | Comma-separated frontend origins, without paths |

The database URL must target the same SQL server named in `AZURE_SQL_SERVER`.
For production this is the database used by the Render backend. SQL passwords
with reserved URL characters must be URL-encoded. The job reads these environment
secrets/variables, not Render configuration or local `.env.production` files.
Keep Public network access set to Selected networks for this public-endpoint flow;
no permanent GitHub runner IP range or broad Allow Azure services exception is
required. The workflow uses `https://api.ipify.org` only to discover the runner's
public IPv4 address; it sends no credentials to that endpoint.

After the reviewed workflow change is pushed, run it on the intended branch with
the target environment and an explicit reviewed revision (for the media expansion,
`20261122_03`), leaving `allow_contract=false`. Keep the job log and confirm the
applied revision before deploying dependent application code.
Use **Run workflow** after publishing workflow changes: **Re-run jobs** retains the
original run's commit and will not pick up a newer workflow file.

References: [Azure OIDC login](https://learn.microsoft.com/en-us/azure/developer/github/connect-from-azure-openid-connect),
[GitHub environment subjects](https://docs.github.com/en/actions/reference/security/oidc#filtering-for-a-specific-environment),
[SQL Security Manager permissions](https://learn.microsoft.com/en-us/azure/role-based-access-control/built-in-roles/databases#sql-security-manager).

### Verification

```powershell
python -m pytest -q
python -m scripts.verify_migrations
```

The second command requires SQL Server and permission to create a **disposable**
`UITConnect_Alembic_Verify_*` database. It never resets the configured database.
It tests empty replay, idempotent upgrades, rejection of drift, data-preserving
adoption, concurrent migration locking, and expand/backfill/contract rollback/gates.
It deletes only its own newly created test database.

CI runs that same check against SQL Server 2022. The separate GitHub Actions
`Database migrations` workflow is called by `cd.yml` for `production` after each merge
to `develop`, and can be dispatched manually for `staging` or `production`.
Configure the selected GitHub environment's `DATABASE_URL`, `JWT_SECRET_KEY`,
`FRONTEND_URL` and `CORS_ALLOWED_ORIGINS` secrets. Allow network access from the
runner to the target SQL Server, or use a suitable private runner.

A release upgrades to `head` and never allows contract revisions. A merge that contains
one stops at the migration, before the VPS and Render are updated. Once the conditions
under "Expand, backfill, contract" hold, dispatch this workflow with `allow_contract=true`,
then use **Re-run failed jobs** on the release.

Render must not deploy before the migration: turn its auto-deploy off and set its deploy
hook as described in the [VPS runbook](../../deploy/vps/README.md#render).

### Semantic Search — `20261222_04`

Revision expand nối tiếp `20261122_03`, tạo bảng `post_embeddings` rỗng, không gọi AI.
Bình kiểm tra Alembic head và triển khai migration trước khi chạy [tác vụ lập chỉ mục](../../docs/development/TESTING.md#semantic-search-việtanh).
Để rollback ứng dụng, dừng tác vụ và tắt cả ba feature flag. Có thể giữ bảng rỗng hoặc dữ liệu đã lập chỉ mục.
Downgrade xóa chỉ mục, cần duyệt riêng theo quy trình contract.
