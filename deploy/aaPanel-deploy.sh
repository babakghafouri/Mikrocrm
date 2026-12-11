#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

APP_DIR="${APP_DIR:-/opt/mikrocrm}"
BACKUP_DIR="${BACKUP_DIR:-$APP_DIR/backups}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:8080/api/ready}"
EXPECTED_SHA="${1:-}"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $# -eq 1 && "$EXPECTED_SHA" =~ ^[0-9a-f]{40}$ ]] ||
  die "Usage: $0 <full CI-verified main commit SHA>"

cd "$APP_DIR"
LOCK_PATH="$(git rev-parse --git-path mikrocrm-deploy.lock)"
exec 9>"$LOCK_PATH"
flock -n 9 || die "Another deployment is already running."
[[ "$(git branch --show-current)" == main ]] || die "Check out main before deploying."
[[ -z "$(git status --porcelain)" ]] || die "Working tree is not clean."

PREVIOUS_SHA="$(git rev-parse HEAD)"
git fetch --no-tags origin refs/heads/main
NEW_SHA="$(git rev-parse FETCH_HEAD)"
[[ "$NEW_SHA" == "$EXPECTED_SHA" ]] || die "Remote main changed; verify CI for $NEW_SHA before deploying."
git merge-base --is-ancestor "$PREVIOUS_SHA" "$NEW_SHA" ||
  die "Local main cannot be fast-forwarded. No services were changed."

ready() {
  local attempt
  for ((attempt=1; attempt<=45; attempt++)); do
    if curl --fail --silent --max-time 3 "$HEALTH_URL" >/dev/null; then
      return 0
    fi
    sleep 2
  done
  return 1
}

mkdir -p -m 700 -- "$BACKUP_DIR"
[[ -d "$BACKUP_DIR" && ! -L "$BACKUP_DIR" ]] || die "Backup path is not a real directory."
chmod 700 -- "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
PARTIAL="$(mktemp -- "$BACKUP_DIR/.mikrocrm-$STAMP-XXXXXXXX.partial")"
BACKUP_NAME="${PARTIAL##*/}"
BACKUP="$BACKUP_DIR/${BACKUP_NAME#.}"
BACKUP="${BACKUP%.partial}.sql.gz"
trap 'rm -f -- "$PARTIAL"' EXIT

echo "==> Creating and checking PostgreSQL backup"
docker compose exec -T db pg_dump -U mikrocrm -d mikrocrm | gzip -c > "$PARTIAL"
gzip -t -- "$PARTIAL"
[[ "$(gzip -dc -- "$PARTIAL" | wc -c)" -gt 0 ]] || die "PostgreSQL backup is empty."
mv -T -- "$PARTIAL" "$BACKUP"
printf 'Backup: %s\n' "$BACKUP"

if [[ "$NEW_SHA" == "$PREVIOUS_SHA" ]]; then
  ready || die "The installed release did not pass readiness."
  printf 'Already installed and ready: %s\n' "$NEW_SHA"
  exit 0
fi

git merge --ff-only "$NEW_SHA"
rollback_code() {
  git reset --keep "$PREVIOUS_SHA"
}

echo "==> Validating configuration and building images"
if ! docker compose config -q || ! docker compose build backend frontend; then
  rollback_code || die "Could not roll back the checkout safely. Containers were not restarted."
  die "Build or configuration failed. Containers were not restarted."
fi

echo "==> Restarting application containers only"
if ! docker compose up -d --no-deps backend frontend || ! ready; then
  echo "ERROR: Deployment failed. Attempting application rollback; database is not restored automatically." >&2
  if rollback_code &&
     docker compose build backend frontend &&
     docker compose up -d --no-deps backend frontend &&
     ready; then
    die "Application rollback is ready at $PREVIOUS_SHA. Backup: $BACKUP"
  fi
  die "Rollback is not verified. Inspect service health. Backup: $BACKUP"
fi

printf 'Deployment successful\nPrevious: %s\nCurrent:  %s\n' "$PREVIOUS_SHA" "$NEW_SHA"
docker compose ps
