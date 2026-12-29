#!/bin/sh
# Usage: sh scripts/backup.sh local | server
set -eu
umask 077
cd "$(dirname "$0")/.."
dest="${BACKUP_ROOT:-./data/backups}/$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$dest"
compose_radar() {
  case "$1" in
    local) shift; docker compose --env-file .env.db -f compose.yaml -f compose.local.yaml "$@";;
    server) shift; docker compose --env-file .env.server -f compose.yaml -f compose.server.yaml "$@";;
    *) exit 2;;
  esac
}
mode=${1:-local}
compose_radar "$mode" exec -T db pg_dump -U radar -Fc radar > "$dest/db.dump"
compose_radar "$mode" exec -T db pg_restore -l < "$dest/db.dump" > "$dest/catalog.txt"
if [ "$mode" = local ]; then
  set -- files
  for folder in extracted fingerprints; do
    if [ -d "data/$folder" ]; then set -- "$@" "$folder"; fi
  done
  COPYFILE_DISABLE=1 tar -C data -czf "$dest/files.tgz" "$@"
else
  compose_radar server exec -T api sh -ec '
    cd /data
    set -- files
    for folder in extracted fingerprints; do
      if [ -d "$folder" ]; then set -- "$@" "$folder"; fi
    done
    tar -czf - "$@"
  ' > "$dest/files.tgz"
fi
tar -tzf "$dest/files.tgz" >/dev/null
(
  cd "$dest"
  if command -v sha256sum >/dev/null; then
    sha256sum db.dump files.tgz > SHA256SUMS
  else
    shasum -a 256 db.dump files.tgz > SHA256SUMS
  fi
)
echo "$dest"
