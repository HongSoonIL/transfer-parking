#!/bin/sh
# 백업 파일로 컨테이너 DB를 통째로 바꾼다. 지금 DB 내용은 사라진다.
#   sh deploy/restore.sh backups/transfer_parking-....dump
set -eu
[ -f "${1:-}" ] || { echo "사용법: sh deploy/restore.sh <백업 파일>" >&2; exit 1; }
file="$(realpath "$1")"
cd "$(dirname "$0")/.."
docker compose up -d --wait db
docker compose exec -T db pg_restore -l < "$file" > /dev/null # 읽을 수 없는 파일이면 지우기 전에 멈춘다
docker compose stop api collector
docker compose exec -T db dropdb -U postgres --force --if-exists transfer_parking
docker compose exec -T db createdb -U postgres transfer_parking
docker compose exec -T db pg_restore -U postgres -d transfer_parking --no-owner --exit-on-error < "$file"
docker compose up -d
echo "복원 완료"
