-- 1단계 데이터 기반 스키마 (PRD 데이터 모델). 여러 번 실행해도 안전하다.
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS stations (
    station_id   text PRIMARY KEY,          -- 원천 역번호
    name         text NOT NULL,
    line         text NOT NULL,
    operator     text,
    geom         geography(Point, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS stations_geom_idx ON stations USING gist (geom);
CREATE INDEX IF NOT EXISTS stations_name_idx ON stations (name);

CREATE TABLE IF NOT EXISTS parking_lots (
    lot_id               text PRIMARY KEY,  -- "{source}:{source_id}"
    source               text NOT NULL,     -- national | seoul
    source_id            text NOT NULL,
    name                 text NOT NULL,
    address              text,
    capacity             integer,
    geom                 geography(Point, 4326) NOT NULL,
    is_free              boolean,
    basic_minutes        integer,
    basic_fee            integer,
    extra_unit_minutes   integer,
    extra_unit_fee       integer,
    daily_max_fee        integer,
    monthly_pass_fee     integer,
    is_transfer_lot      boolean NOT NULL DEFAULT false,
    lot_type             text,              -- 노상 | 노외 | 부설
    transfer_fee_note    text,              -- 환승주차장 데이터의 요금 원문
    weekday_open         text, weekday_close  text,   -- 'HH:MM', 종료 '24:00' 가능
    saturday_open        text, saturday_close text,
    holiday_open         text, holiday_close  text,
    is_24h               boolean NOT NULL DEFAULT false,
    reference_date       date,              -- 데이터 기준일 (상세 화면 표시)
    seoul_code           text UNIQUE,       -- 서울 실시간 API PKLT_CD
    loaded_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS parking_lots_geom_idx ON parking_lots USING gist (geom);

CREATE TABLE IF NOT EXISTS station_parking (
    station_id         text NOT NULL REFERENCES stations ON DELETE CASCADE,
    lot_id             text NOT NULL REFERENCES parking_lots ON DELETE CASCADE,
    straight_m         real NOT NULL,
    walk_m             real NOT NULL,
    walk_min           real NOT NULL,
    match_reason       text NOT NULL,      -- walk | transfer_list | station_name
    PRIMARY KEY (station_id, lot_id)
);
CREATE INDEX IF NOT EXISTS station_parking_lot_idx ON station_parking (lot_id);

-- 서울 실시간. 주차장 데이터를 다시 적재해도 기록이 남도록 lot_id가 아닌 seoul_code로 둔다.
CREATE TABLE IF NOT EXISTS parking_live (
    seoul_code    text NOT NULL,
    observed_at   timestamp NOT NULL,       -- 원천 갱신 시각 (KST)
    capacity      integer,
    occupied      integer,
    available     integer,
    collected_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (seoul_code, observed_at)
);

-- 환승주차장 CSV 연결 결과 (지도 검증·누락 점검용)
CREATE TABLE IF NOT EXISTS transfer_lot_links (
    id            serial PRIMARY KEY,
    line          text,
    station_name  text NOT NULL,
    lot_name      text NOT NULL,
    exit_no       text,
    capacity      integer,
    fee_text      text,
    lot_id        text REFERENCES parking_lots ON DELETE SET NULL,
    reason        text NOT NULL
);

-- 기존 DB 업그레이드 (적재 때마다 TRUNCATE 후 다시 채우므로 기본값은 임시)
ALTER TABLE parking_lots ADD COLUMN IF NOT EXISTS lot_type text;
ALTER TABLE station_parking ADD COLUMN IF NOT EXISTS match_reason text NOT NULL DEFAULT 'walk';
ALTER TABLE station_parking DROP COLUMN IF EXISTS via_transfer_list;

-- 2단계 경로 엔진: 외부 API 응답 캐시 (PRD 호출량 줄이기). 키는 adapters/cache.py가 만든다.
CREATE TABLE IF NOT EXISTS route_cache (
    cache_key    text PRIMARY KEY,
    provider     text NOT NULL,             -- kakao_drive | odsay_path | odsay_timetable | opinet
    response     jsonb NOT NULL,
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS route_cache_expires_idx ON route_cache (expires_at);
