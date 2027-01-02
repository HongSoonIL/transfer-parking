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
    source               text NOT NULL,     -- national | seoul | manual | transfer_list | rail_station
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
    provider     text NOT NULL,             -- kakao_drive | kakao_transit | tmap_transit | opinet
    response     jsonb NOT NULL,
    fetched_at   timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS route_cache_expires_idx ON route_cache (expires_at);

-- 지하철 시각표 (TAGO 지하철정보, batch.timetables로 월 1회). 첫 열차 대기·환승 대기·막차 계산에 쓴다.
CREATE TABLE IF NOT EXISTS subway_stations_tago (
    tago_id      text PRIMARY KEY,           -- 예: MTRKRK4K333
    name         text NOT NULL,              -- TAGO 역 이름 원문 (예: 월롱(서영대학교))
    base_name    text NOT NULL,              -- engine.models.station_base (예: 월롱)
    line_raw     text NOT NULL,              -- TAGO 노선 이름 원문 (예: 경의중앙)
    line         text NOT NULL,              -- engine.lines.canonical_line (예: 경의중앙선)
    loaded_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS subway_stations_tago_line_idx ON subway_stations_tago (line, base_name);

CREATE TABLE IF NOT EXISTS subway_timetables (
    tago_id      text NOT NULL REFERENCES subway_stations_tago ON DELETE CASCADE,
    day_type     text NOT NULL,              -- weekday | saturday | holiday
    up_down      text NOT NULL,              -- U | D (어느 쪽이 어느 역으로 가는지는 engine.timetable_match가 정한다)
    trains       jsonb NOT NULL,             -- [[출발 분|null, 도착 분|null, 종착역]], 분은 그날 0시 기준 (0~3시는 +24시간)
    loaded_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tago_id, day_type, up_down)
);

-- 역별 시간대별 승차 인원 (서울 열린데이터 CardSubwayTime, 월 합계 ÷ 일수). 주차 상태 문구(실시간 없는 곳)에 쓴다.
CREATE TABLE IF NOT EXISTS ridership_hourly (
    station_name    text NOT NULL,           -- station_base 이름 (노선별 행은 합침)
    hour            smallint NOT NULL,       -- 0~23시 (그 1시간 동안 승차)
    riders_per_day  real NOT NULL,
    use_month       text NOT NULL,           -- YYYYMM
    PRIMARY KEY (station_name, hour)
);

-- 역별 요일 유형 보정 계수 (CardSubwayStatsNew 일별 승차: 요일 유형 중앙값 ÷ 그달 일 평균). ridership_hourly에 곱해 쓴다.
CREATE TABLE IF NOT EXISTS ridership_day_factor (
    station_name    text NOT NULL,
    day_type        text NOT NULL,           -- weekday | saturday | holiday
    factor          real NOT NULL,
    use_month       text NOT NULL,
    PRIMARY KEY (station_name, day_type)
);

-- 기차 시각표·운임 (코레일 홈페이지 공개 파일, batch.rail). 경로 API가 기차를 주지 않아 탈 열차를 직접 고른다 (engine/rail.py).
CREATE TABLE IF NOT EXISTS rail_stations (
    name         text PRIMARY KEY,           -- 시각표의 역 이름 (예: 평택, 판교(경기))
    geom         geography(Point, 4326) NOT NULL,
    loaded_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS rail_trains (
    train_no     text NOT NULL,
    days         text NOT NULL,              -- 다니는 요일, 월~일 순서 (평일만 '1111100')
    kind         text NOT NULL,              -- KTX | KTX-산천 | ITX-마음 | 무궁화호 …
    stops        jsonb NOT NULL,             -- [[역, 분]], 분은 그날 0시 기준 (자정을 넘기면 +24시간)
    basis_date   date,                       -- 시각표 기준일
    loaded_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (train_no, days)
);

CREATE TABLE IF NOT EXISTS rail_fares (
    fare_group   text NOT NULL,              -- ktx | itx | mugunghwa | itx_cheongchun
    station_a    text NOT NULL,              -- 두 역 이름은 가나다순
    station_b    text NOT NULL,
    fare         integer NOT NULL,           -- 일반실 요금 (원)
    PRIMARY KEY (fare_group, station_a, station_b)
);

-- 외부 API 하루 호출 수 (한국 날짜, adapters/usage.py). 공개 서버에서 무료 한도를 넘지 않게 막는다.
CREATE TABLE IF NOT EXISTS api_usage (
    day          date NOT NULL,
    provider     text NOT NULL,              -- kakao_transit | tmap_transit | tmap_express | kakao_drive | kakao_local
    calls        integer NOT NULL,
    PRIMARY KEY (day, provider)
);
