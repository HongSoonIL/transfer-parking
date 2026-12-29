# postgis/postgis 이미지는 Arm(Oracle 무료 서버)용이 없어 공식 postgres에 PostGIS를 더한다
FROM postgres:17-bookworm
RUN apt-get update \
 && apt-get install -y --no-install-recommends postgresql-17-postgis-3 \
 && rm -rf /var/lib/apt/lists/*
