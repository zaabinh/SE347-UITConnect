# Release to production

Each push to `develop` runs `ci.yml`. When its tests pass, it calls `cd.yml`:

1. Build and test the AI service and outbox worker images. Push them to GHCR, tagged with the commit.
2. Run database migrations, without contract revisions.
3. Start those images on the VPS, and start the Render deployment.

Vercel deploys the frontend by itself. A commit that `develop` has moved past is skipped.

`deploy.sh` keeps a release only if the AI service is healthy and the worker can read the
outbox table. Otherwise it starts the previous release again and the job fails. It does not
undo migrations, so the previous release must work with the new schema.
Both services restart on each release. Semantic search and AI drafts are unavailable while
the AI service loads its model.

## Roll back

The VPS keeps the current and the previous images. To run the previous commit:

```bash
sudo /opt/uitconnect-vultr/deploy.sh <full commit SHA>
```

The next merge to `develop` replaces it, so revert the faulty commit as well.

## Update these files

CI does not copy `compose.yaml` or `deploy.sh` to the VPS. After a change is merged, copy them:

```bash
scp deploy/vps/{compose.yaml,deploy.sh} <vps>:/tmp/
ssh <vps> 'cd /tmp && sudo install -m 644 compose.yaml /opt/uitconnect-vultr/ && sudo install -m 755 deploy.sh /opt/uitconnect-vultr/'
```

Service settings stay in `/opt/uitconnect-vultr/secrets/*.env` on the VPS. Add a new setting
there before you merge code that needs it.

## One-time setup

CI signs in as `deploy` with its own SSH key. In `~deploy/.ssh/authorized_keys`, that key can only
start `deploy.sh`:

```text
restrict,command="sudo -n /opt/uitconnect-vultr/deploy.sh \"$SSH_ORIGINAL_COMMAND\"" ssh-ed25519 AAAA... github-actions
```

Set these secrets in the GitHub environment `production`. The database settings are described in the
[migration runbook](../../backend/alembic/README.md).

| Secret | Value |
| --- | --- |
| `VPS_HOST` | Address of the VPS |
| `VPS_SSH_KEY` | Private key of the CI key pair |
| `VPS_KNOWN_HOSTS` | The VPS host key as a `known_hosts` line, checked against the server |
| `RENDER_DEPLOY_HOOK_URL` | See below |

The images are private. CI sends its own GHCR token to the VPS, which expires when the job ends.

### Render

By default Render deploys as soon as a commit is pushed, before the migration. In the service's
**Settings**, set **Auto-Deploy** to **Off** and save the **Deploy Hook** URL as
`RENDER_DEPLOY_HOOK_URL`, exactly as Render shows it (it ends with `?key=...`). `cd.yml` adds the
commit it has just migrated, so Render never deploys a newer one. Without that secret, `cd.yml` shows a warning and leaves Render alone.
