#!/bin/sh
# DB 백업. 저장소 루트의 backups/에 최근 7개를 둔다. 서버가 회수되면 함께 사라지므로 PC로도 내려받는다.
# 외부 경로 응답(route_cache)은 약관상 오래 저장하지 않으므로 뺀다.
set -eu
umask 077
cd "$(dirname "$0")/.."
mkdir -p backups
out="backups/transfer_parking-$(date +%Y%m%d-%H%M%S).dump"
trap 'rm -f "$out.tmp"' EXIT
docker compose exec -T db pg_dump -U postgres -d transfer_parking -Fc --no-owner \
  --exclude-table-data=route_cache > "$out.tmp"
mv "$out.tmp" "$out"
ls -1t backups/transfer_parking-*.dump | tail -n +8 | xargs -r rm -f --
echo "$out"
