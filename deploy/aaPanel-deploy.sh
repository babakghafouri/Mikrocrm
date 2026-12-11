#!/usr/bin/env bash
set -Eeuo pipefail

APP_DIR="${APP_DIR:-/opt/mikrocrm}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080/api/ready}"

cd "$APP_DIR"
if [[ -n "$(git status --porcelain)" ]]; then
  echo "ERROR: Working tree is not clean. Commit or stash local changes first." >&2
  exit 1
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

echo "==> Creating PostgreSQL backup"
docker compose exec -T db pg_dump -U mikrocrm -d mikrocrm | gzip -c > "$BACKUP_DIR/mikrocrm-$STAMP.sql.gz"
test -s "$BACKUP_DIR/mikrocrm-$STAMP.sql.gz"

echo "==> Fetching latest main"
git fetch origin main
git switch main
PREVIOUS_SHA="$(git rev-parse HEAD)"
git pull --ff-only origin main
NEW_SHA="$(git rev-parse HEAD)"

rollback() {
  echo "ERROR: Deployment failed. Rolling back application code to $PREVIOUS_SHA" >&2
  git reset --hard "$PREVIOUS_SHA"
  docker compose up -d --build --remove-orphans
}

echo "==> Validating Compose configuration"
if ! docker compose config -q; then
  rollback
  exit 1
fi

echo "==> Building and starting MikroCRM"
if ! docker compose up -d --build --remove-orphans; then
  rollback
  exit 1
fi

echo "==> Waiting for readiness"
READY=0
for attempt in $(seq 1 45); do
  if curl --fail --silent --show-error "$HEALTH_URL" >/dev/null; then
    READY=1
    break
  fi
  sleep 2
done

if [[ "$READY" -ne 1 ]]; then
  rollback
  echo "Rollback attempted. Inspect: docker compose ps -a && docker compose logs --tail=200"
  exit 1
fi

echo "==> Deployment successful"
echo "Previous: $PREVIOUS_SHA"
echo "Current:  $NEW_SHA"
echo "Backup:   $BACKUP_DIR/mikrocrm-$STAMP.sql.gz"
docker compose ps
