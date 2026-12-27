#!/usr/bin/env bash
# Run the AI service and outbox worker images of one commit; return to the previous commit if they fail.
# Usage: deploy.sh <40-character commit>. CI sends a short-lived GHCR token on stdin.
set -euo pipefail
cd "$(dirname "$0")"

rev=${1:-}
[[ $rev =~ ^[0-9a-f]{40}$ ]] || { echo 'Expected a full commit SHA.' >&2; exit 2; }
exec 9> .deploy.lock
flock -w 900 9
old=$(sed -n 's/^REV=//p' .env)

# Start both services at a commit and check them. compose.yaml picks the image tag from REV.
start() {
  export REV=$1
  # --wait covers the AI service, whose health check needs a loaded embedding model.
  docker compose --profile mail up -d --no-build --wait --wait-timeout 180 ai-service outbox-worker || return 1
  # The worker keeps running when its database fails, so ask it to read the queue. It exits 1 when
  # old events have failed, which says nothing about this release: only the printed counts matter.
  for _ in {1..6}; do
    if grep -q '"healthy"' <<<"$(docker compose --profile mail exec -T outbox-worker \
      python -m scripts.outbox_worker --status < /dev/null)"; then return 0; fi
    sleep 5
  done
  return 1
}

# Keep the token out of root's Docker configuration.
DOCKER_CONFIG=$(mktemp -d)
export DOCKER_CONFIG
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
token=
if [[ ! -t 0 ]]; then read -r -t 30 token || true; fi
if [[ -n $token ]]; then
  docker login ghcr.io --username github-actions --password-stdin <<<"$token" > /dev/null
fi
# Images are tagged by commit and never change, so a local copy needs no download or token.
REV=$rev docker compose --profile mail pull --quiet --policy missing ai-service outbox-worker

if ! start "$rev"; then
  # Container logs stay on the server: the CI log is public.
  echo "Release $rev failed its checks. Returning to $old." >&2
  start "$old" || echo "The previous release $old is unhealthy too." >&2
  exit 1
fi
echo "REV=$rev" > .env
echo "Running $rev"

# Keep this release and the previous one, so a rollback needs no download.
docker images --filter 'reference=ghcr.io/zaabinh/uitconnect-*' --format '{{.Repository}}:{{.Tag}}' \
  | grep -v -e ":$rev\$" -e ":$old\$" | xargs -r docker rmi || true
