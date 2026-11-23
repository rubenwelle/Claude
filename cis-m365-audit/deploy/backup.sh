#!/usr/bin/env bash
# Nachtelijke back-up van database en runmappen (bewijs, rapporten) naar S3.
# Gebruik de IAM-rol van de VM (geen toegangssleutels op schijf). Voorbeeld-cron:
#   15 2 * * *  /opt/cis-audit/deploy/backup.sh s3://jullie-bucket/cis-audit >> /var/log/cis-backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")"
dest="${1:?gebruik: backup.sh s3://bucket/pad}"
stamp="$(date -u +%Y%m%d-%H%M%S)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
docker compose exec -T db pg_dump -U cis -d cis --format=custom > "$tmp/db-$stamp.dump"
docker compose run --rm --no-deps --user 0 -v "$tmp:/backup" --entrypoint tar web -czf "/backup/data-$stamp.tar.gz" -C /data .
aws s3 cp "$tmp/db-$stamp.dump" "$dest/db/" --only-show-errors
aws s3 cp "$tmp/data-$stamp.tar.gz" "$dest/data/" --only-show-errors
echo "$stamp back-up naar $dest geschreven"
