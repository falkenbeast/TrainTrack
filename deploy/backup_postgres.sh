#!/usr/bin/env bash
# TrainTrack Automated PostgreSQL/PostGIS Backup Script
# Creates a compressed custom-format dump (`pg_dump -Fc`), verifies its TOC
# with `pg_restore --list`, prunes old local backups (RETENTION_DAYS), and
# optionally uploads to Cloudflare R2 when R2 credentials are configured.
#
# Never stores credentials in this script or prints passwords to logs.
# Schedule via cron on the VPS (example: daily at 03:15 UTC):
#   15 3 * * * /opt/traintrack/deploy/backup_postgres.sh >> /var/log/traintrack-backup.log 2>&1

set -euo pipefail

APP_DIR="${APP_DIR:-/opt/traintrack}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/traintrack}"
DB_CONTAINER="${DB_CONTAINER:-traintrack-prod-db}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
ENV_FILE="${ENV_FILE:-${APP_DIR}/backend/.env}"

log() {
  printf '%s | %s\n' "$(date -u +"%Y-%m-%dT%H:%M:%SZ")" "$*"
}

if [[ ! -f "${ENV_FILE}" ]]; then
  log "ERROR: Environment file not found at ${ENV_FILE}"
  exit 1
fi

# Read only POSTGRES_USER and POSTGRES_DB safely without printing values.
POSTGRES_USER="$(grep -E '^POSTGRES_USER=' "${ENV_FILE}" | tail -n1 | cut -d= -f2- | tr -d '\r' | sed 's/^"//;s/"$//')"
POSTGRES_DB="$(grep -E '^POSTGRES_DB=' "${ENV_FILE}" | tail -n1 | cut -d= -f2- | tr -d '\r' | sed 's/^"//;s/"$//')"

if [[ -z "${POSTGRES_USER}" || -z "${POSTGRES_DB}" ]]; then
  log "ERROR: POSTGRES_USER or POSTGRES_DB missing in ${ENV_FILE}"
  exit 1
fi

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

STAMP="$(date -u +"%Y%m%dT%H%M%SZ")"
DUMP_FILE="${BACKUP_DIR}/traintrack_${STAMP}.dump"
TMP_FILE="${DUMP_FILE}.partial"

cleanup() {
  rm -f "${TMP_FILE}"
}
trap cleanup EXIT

log "INFO: Starting pg_dump -Fc for database '${POSTGRES_DB}'..."
docker exec -i "${DB_CONTAINER}" \
  pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Fc --no-owner --no-acl -Z 6 \
  > "${TMP_FILE}"

# Verify backup archive integrity before promoting to final filename.
log "INFO: Verifying dump archive TOC..."
docker exec -i "${DB_CONTAINER}" pg_restore --list < "${TMP_FILE}" > /dev/null

mv "${TMP_FILE}" "${DUMP_FILE}"
chmod 600 "${DUMP_FILE}"
SIZE_HUMAN="$(du -h "${DUMP_FILE}" | awk '{print $1}')"
log "INFO: Backup verified successfully: ${DUMP_FILE} (${SIZE_HUMAN})"

# Optional Cloudflare R2 off-server upload (requires awscli configured for R2).
# Set these in /etc/traintrack-backup.env or environment (never commit secrets):
#   R2_BUCKET=traintrack-backups
#   R2_ENDPOINT_URL=https://<ACCOUNT_ID>.r2.cloudflarestorage.com
#   AWS_ACCESS_KEY_ID=<R2_ACCESS_KEY>
#   AWS_SECRET_ACCESS_KEY=<R2_SECRET_KEY>
if [[ -n "${R2_BUCKET:-}" && -n "${R2_ENDPOINT_URL:-}" ]]; then
  if command -v aws >/dev/null 2>&1; then
    log "INFO: Uploading backup to Cloudflare R2 bucket '${R2_BUCKET}'..."
    aws s3 cp "${DUMP_FILE}" "s3://${R2_BUCKET}/postgres/$(basename "${DUMP_FILE}")" \
      --endpoint-url "${R2_ENDPOINT_URL}" \
      --only-show-errors
    log "INFO: Off-server upload to R2 completed."
  else
    log "WARNING: R2_BUCKET configured but 'aws' CLI is not installed; skipped remote upload."
  fi
else
  log "INFO: R2 off-server upload not configured (local backup retained)."
fi

# Retention pruning (default 14 days; keep between 7 and 30 days recommended).
DELETED_COUNT="$(find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'traintrack_*.dump' -mtime +"${RETENTION_DAYS}" -print -delete | wc -l | tr -d ' ')"
log "INFO: Pruned ${DELETED_COUNT} backup(s) older than ${RETENTION_DAYS} days."
