#!/usr/bin/env bash
# Test deploy.sh with a fake `docker` command. Linux only (needs flock). Run: bash deploy/vps/test_deploy.sh
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
old=$(printf 'a%.0s' {1..40})
new=$(printf 'b%.0s' {1..40})

# Fake docker: records each call with its REV, and fails where BROKEN names the commit and step.
mkdir "$work/bin"
cat > "$work/bin/docker" <<'FAKE'
#!/usr/bin/env bash
echo "REV=${REV:-} docker $*" >> "$CALLS"
case "$*" in
  login*) cat >> "$CALLS" ;;
  *" pull "*) [[ $BROKEN != pull ]] ;;
  *" up "*) [[ $BROKEN != "up $REV" ]] ;;
  # The real command exits 1 when old events have failed. That must not count as a broken deployment.
  *" exec "*) [[ $BROKEN != "worker $REV" ]] && echo '{"failed": 1, "healthy": false}'; exit 1 ;;
  images*) printf 'ghcr.io/zaabinh/uitconnect-ai:%s\n' "$NEW" "$OLD" stale ;;
esac
FAKE
printf '#!/bin/sh\n' > "$work/bin/sleep"
chmod +x "$work/bin/"*

# run <what is broken> <argument>: start from commit $old, set $status, $log and $current.
run() {
  rm -rf "$work/app"; mkdir "$work/app"
  cp "$here/deploy.sh" "$work/app/"
  echo "REV=$old" > "$work/app/.env"
  : > "$work/calls"
  status=0
  echo test-token | PATH="$work/bin:$PATH" CALLS="$work/calls" BROKEN="$1" OLD="$old" NEW="$new" \
    bash "$work/app/deploy.sh" "$2" > "$work/out" 2>&1 || status=$?
  log=$(cat "$work/calls")
  current=$(cat "$work/app/.env")
}
check() { if ! eval "$2"; then echo "FAIL: $1"; echo "$log"; cat "$work/out"; exit 1; fi; echo "ok: $1"; }

run none "$new"
check 'a healthy release is kept' '[[ $status == 0 && $current == "REV=$new" ]]'
check 'only images of older releases are removed' '[[ $(grep " rmi " <<<"$log") == *uitconnect-ai:stale && $(grep -c " rmi " <<<"$log") == 1 ]]'
check 'the token is not passed as an argument or printed' '! grep -q "docker.*test-token" <<<"$log" && ! grep -q test-token "$work/out"'

for broken in "up $new" "worker $new"; do
  run "$broken" "$new"
  check "rolls back when '${broken%% *}' fails" '[[ $status == 1 && $current == "REV=$old" ]] && tail -2 <<<"$log" | grep -q "REV=$old .* up "'
done

run pull "$new"
check 'a failed download leaves the running release alone' '[[ $status != 0 && $current == "REV=$old" ]] && ! grep -q " up " <<<"$log"'

for bad in '' develop "$new; id" "../$new"; do
  run none "$bad"
  check "refuses '$bad'" '[[ $status == 2 && -z $log && $current == "REV=$old" ]]'
done
