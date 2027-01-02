# 공개 서버 배포

앱이 어디서나 `https://고정 도메인`으로 붙도록 서버 한 대에 전부 올린다. 런칭 전 테스트는 Oracle 무료 서버를 쓴다 (2026-12-29 결정). 가입 화면에 한국 리전이 없으면 오사카를 고른다. 구성이 Docker라 다른 업체의 서버에서도 같다.

```
[앱] → https://도메인 → caddy (HTTPS 인증서 자동) → api → db (PostgreSQL 17 + PostGIS)
                                                    collector (서울 실시간 5분) ↗
```

| 파일 | 내용 |
|---|---|
| `compose.yaml` | 서비스 4개. 밖에 여는 것은 caddy의 80·443뿐 |
| `deploy/server.Dockerfile` | API·수집기·배치가 같이 쓰는 이미지 (시간대 Asia/Seoul) |
| `deploy/db.Dockerfile` | 공식 postgres + PostGIS (Arm용으로 직접 만든다) |
| `deploy/Caddyfile` | HTTPS와 요청 크기 제한 (64KB) |
| `deploy/backup.sh` · `restore.sh` | DB 백업(최근 7개) · 복원 |
| `server/cli/check_apis.py` | 외부 API가 그 서버에서 응답하는지 확인 |

## `.env` (서버의 저장소 루트)

PC의 `.env`에 있는 API 키에 세 개를 더한다. `DATABASE_URL`은 compose가 컨테이너 DB로 바꾼다.

| 변수 | 값 |
|---|---|
| `DOMAIN` | 서버 IP를 가리키는 도메인 (`https://` 없이) |
| `APP_TOKEN` | `python -c "import secrets; print(secrets.token_urlsafe(32))"`. 앱 `dart_defines.json`과 같은 값 |
| `DB_PASSWORD` | `python -c "import secrets; print(secrets.token_hex(24))"`. 접속 주소에 들어가므로 영문·숫자만. DB를 처음 만들 때 정해지고, 나중에 `.env`만 바꾸면 접속이 안 된다 |

서버에서는 `chmod 600 .env`로 다른 사용자가 못 읽게 한다.

## 순서

1. **외부 API부터 확인한다.** 국내 API가 해외 서버를 막으면 여기서 멈추고 서울 리전 서버로 바꾼다. (실제 API를 하나씩 부른다. TMAP은 하루 10건 중 1건)

   ```sh
   docker compose build
   docker compose run --rm --no-deps api python -m cli.check_apis
   ```

2. PC에서 DB를 내보내 서버의 저장소 루트로 옮긴다. 외부 경로 응답(route_cache)은 약관 때문에 뺀다.

   ```powershell
   & "C:\Program Files\PostgreSQL\17\bin\pg_dump.exe" -d "<PC의 DATABASE_URL>" -Fc --no-owner --exclude-table-data=route_cache -f transfer_parking.dump
   scp transfer_parking.dump <서버>:<저장소 경로>/
   ```

3. 복원하면서 전체를 켠다. 서버의 80·443 포트를 열고 도메인이 서버 IP를 가리킨 뒤에 한다 (인증서 발급에 필요).

   ```sh
   sh deploy/restore.sh transfer_parking.dump
   curl https://<도메인>/health
   ```

4. `app/dart_defines.json`의 `API_BASE_URL`을 `https://<도메인>`, `APP_TOKEN`을 서버와 같은 값으로 바꿔 앱을 새로 빌드한다.

## 기차 데이터만 옮기기

이미 켜 둔 서버에 기차·버스 환승(2027-01-02)을 넣을 때, 또는 기차 시각표가 바뀌었을 때. DB를 통째로 바꾸지 않아 서버가 모은 실시간 기록이 남는다.

1. 서버에서 새 코드를 켠다. 엑셀을 읽는 `xlrd`가 늘어 이미지를 다시 만들어야 한다. API가 켜지면서 `rail_*` 테이블을 만들고 옛 역 이름 7곳을 고친다.

   ```sh
   git pull && docker compose up -d --build
   ```

2. PC에서 `python -m batch.rail`로 적재한 기차 데이터를 내보낸다 (docs/data-sources.md). 컨테이너 안에는 원천 파일을 둘 곳이 없어 배치는 PC에서 돌린다.

   ```powershell
   $env:PGCLIENTENCODING = "UTF8"   # 없으면 한글이 CP949로 나간다
   $bin = "C:\Program Files\PostgreSQL\17\bin"
   & "$bin\pg_dump.exe" -d "<PC의 DATABASE_URL>" --data-only --no-owner -t rail_stations -t rail_trains -t rail_fares -f rail.sql
   & "$bin\psql.exe" -d "<PC의 DATABASE_URL>" -c "\copy (SELECT * FROM parking_lots WHERE source = 'rail_station') TO 'rail_lots.tsv'"
   scp rail.sql rail_lots.tsv <서버>:<저장소 경로>/
   ```

3. 서버에서 넣는다. 다시 돌려도 된다. 넣은 뒤 두 파일은 지운다 (커밋하지 않는다).

   ```sh
   db="docker compose exec -T db psql -U postgres -d transfer_parking -q -1 -v ON_ERROR_STOP=1"
   $db -c "TRUNCATE rail_stations, rail_trains, rail_fares" -f - < rail.sql
   $db -c "DELETE FROM parking_lots WHERE source = 'rail_station'" -c "\copy parking_lots FROM PSTDIN" < rail_lots.tsv
   docker compose restart api
   ```

기차 데이터가 없어도 서버는 돌아간다. 그때는 기차역 후보와 기차를 타는 '대중교통만'만 빠진다. 앱은 서버보다 먼저 올려도 된다 (예전 서버의 응답도 읽는다).

## 운영

- 상태 `docker compose ps`, 로그 `docker compose logs -f api collector`, 새 코드 반영 `git pull && docker compose up -d --build`
- 배치: `docker compose run --rm collector python -m batch.ridership`, `batch.timetables --refresh`. `batch.load`와 `batch.rail`은 원천 파일(`data/raw`)이 필요해 PC에서 돌리고 DB를 옮긴다.
- 백업: `sh deploy/backup.sh`를 cron으로 매일 돌리고, **PC로도 내려받는다**. Oracle은 7일 동안 거의 쓰지 않은 무료 서버를 회수할 수 있다.
- `docker compose down`은 데이터를 남긴다. **`down -v`는 DB와 인증서를 지운다.**
- PC에서 시험: `DOMAIN=localhost BIND=127.0.0.1`로 켜면 이 PC에서만 열리고 자체 서명 인증서를 쓴다 (`curl -k`).
- 로그에는 접속 주소와 검색한 장소가 남는다 (서비스마다 최대 30MB). 다른 사람에게 앱을 나눠 주기 전에 줄일지 정한다.
