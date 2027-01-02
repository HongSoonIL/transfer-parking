# 1단계 데이터 소스와 실행 방법

PRD "개발 로드맵 1. 데이터 기반"의 작업 메모. 원천 파일은 `data/raw/`에 두고 커밋하지 않는다.

## 원천별 상태

| 데이터 | 받는 방법 | 넣을 곳 | 비고 |
|---|---|---|---|
| 역 위치 — 서울 역사마스터 `subwayStationMaster` (기본) | API 자동 (`SEOUL_OPEN_API_KEY`) | `data/raw/cache/`에 캐시 | 수도권 784역. 부산·대구·대전·광주 역은 없음 (MVP 범위는 수도권이라 충분). 이름이 바뀐 7곳은 옛 이름으로 와서 적재 때 고친다 (`engine/lines.RENAMED_STATIONS`) |
| 역 위치 — 전국도시철도역사정보표준데이터 (선택) | [data.go.kr/data/15013205](https://www.data.go.kr/data/15013205/standard.do) 파일 | `data/raw/stations/` | 2026-11 현재 다운로드 안 됨. 파일을 넣으면 API 대신 이것을 쓴다 |
| 주차장 — 전국주차장정보표준데이터 | API (`DATA_GO_KR_SERVICE_KEY`) **또는** 파일 | API면 자동, 파일이면 `data/raw/parking/` | API는 포털에서 **활용신청 승인**이 필요. 승인 전 키는 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR` |
| 환승주차장 — 국가철도공단 노선별 CSV | data.go.kr에서 "국가철도공단 환승주차장" 검색 → 노선별 CSV 다운로드 (예: [서울교통공사](https://www.data.go.kr/data/15086929/fileData.do), [수도권1호선](https://www.data.go.kr/data/15086926/fileData.do)) | `data/raw/transfer/` | 좌표 없음. 역 이름 + 주차장 이름으로 주차장과 잇는다. 파일 수 제한 없음 |
| 서울 공영주차장 안내 — `GetParkInfo` | API 자동 (`SEOUL_OPEN_API_KEY`) | `data/raw/cache/`에 캐시 | 좌표는 899곳 중 122곳에만 있음. 실시간 주차장 코드 연결용 |
| 서울 실시간 — `GetParkingInfo` | API 자동 | DB `parking_live` | 122곳, 좌표 없음 → `PKLT_CD`로 위 데이터와 연결 |
| 지하철 시각표 — 국토교통부(TAGO) 지하철정보 | API (`DATA_GO_KR_SERVICE_KEY`, [활용신청](https://www.data.go.kr/data/15098554/openapi.do)) | DB `subway_stations_tago`, `subway_timetables` | `batch.timetables`. 수도권 역(ID 접두어)만. 코레일·GTX-A·공항철도·서해선 포함. 코레일은 토요일 시각표가 비어 휴일 것을 쓴다 |
| 기차 시각표·운임 — 한국철도공사 홈페이지 [열차시각표 게시판](https://www.korail.com/ticket/reserve/train-timeTable) | 파일 자동 (로그인·키·캡차 없음) | `data/raw/rail/`, DB `rail_trains`·`rail_fares` | `batch.rail`. 일반열차·KTX(수서발 SRT 포함)·ITX-청춘 시각표와 운임표 엑셀. 2026-11-01 기준 1,069편. 임시·관광열차는 뺀다. 예매·열차 조회 화면은 자동 접속을 막아 둔 곳이라 부르지 않는다 |
| 기차역 좌표·역 주차장 — 카카오 로컬 | API 자동 (`KAKAO_REST_API_KEY`) | `data/raw/cache/rail_*.json`, DB `rail_stations`, `parking_lots`(`source = rail_station`) | `batch.rail`이 시각표에 나온 역(267곳)의 좌표를 찾고, 근처에 쓸 만한 주차장이 없는 역만 '그 역 + 주차장' 이름의 주차장을 찾는다 (84곳, 면수·요금 모름) |
| 시간대별 승차 인원 — 서울 열린데이터 `CardSubwayTime` (지하철 호선별 역별 시간대별 승하차) | API 자동 (`SEOUL_OPEN_API_KEY`) | DB `ridership_hourly` | `batch.ridership`. 월 합계라 하루 평균(÷ 일수)으로 넣는다. 노선별 행은 역 이름으로 합친다. 경의선·일산선·경원선 등 코레일 포함, **GTX-A·신분당선 없음**. 2026-10 기준 529역 |
| 요일 유형 보정 — 서울 열린데이터 `CardSubwayStatsNew` (지하철 호선별 역별 일별 승하차) | API 자동 (`SEOUL_OPEN_API_KEY`) | DB `ridership_day_factor` | `batch.ridership`이 같은 달 31일치를 받아 역마다 (요일 유형별 일 승차 중앙값 ÷ 그달 일 평균)을 넣는다. 공휴일 목록 없이 중앙값으로 버틴다 |

data.go.kr 파일 다운로드는 캡차 인증이 있어서 자동으로 받지 않는다. 직접 받아 폴더에 넣는다.

유가는 2단계에서 배치 대신 오피넷을 요청 때 불러 `route_cache`에 12시간 캐시한다 (docs/route-engine.md).

## 처음 한 번

```powershell
# 저장소 루트에서
python -m venv .venv
.venv\Scripts\python -m pip install -r server\requirements-dev.txt
```

PostgreSQL 17 + PostGIS 3.7이 필요하다. DB 이름은 `transfer_parking`, 접속 정보는 `.env`의 `DATABASE_URL`.

## 실행 (server 폴더에서)

```powershell
cd server
..\.venv\Scripts\python -m batch.load              # 역·주차장·환승주차장 적재 + 매칭 (스키마 자동 생성)
..\.venv\Scripts\python -m batch.load --refresh    # 외부 API를 다시 받기 (월 1회)
..\.venv\Scripts\python -m batch.collect_live --loop   # 서울 실시간 5분 수집 (켜 두기)
..\.venv\Scripts\python -m batch.timetables       # 지하철 시각표 (처음 약 30분, 받은 역은 건너뜀)
..\.venv\Scripts\python -m batch.timetables --refresh   # 시각표 다시 받기 (월 1회)
..\.venv\Scripts\python -m batch.ridership      # 시간대별 승차 인원 + 요일 보정, 가장 최근 달 (월 1회, API 32건)
..\.venv\Scripts\python -m batch.rail           # 기차 시각표·운임·역·역 주차장 (batch.load 다음에. 받아 둔 파일이 있으면 다시 쓴다)
..\.venv\Scripts\python -m batch.rail --refresh # 게시판에서 새로 받기 (시각표가 바뀔 때, 1년에 몇 번)
..\.venv\Scripts\python -m batch.export_map        # data/out/match_map.html 생성 → 브라우저로 열기
..\.venv\Scripts\python -m pytest                  # 테스트 (외부 API 호출 없음)
```

## 매칭 규칙 (초기값, `server/config.py`)

- 역 중심에서 직선거리 × 1.3 = 추정 도보거리. 500m 이하면 매칭.
- 환승주차장 목록에 그 역 이름으로 올라 있는 주차장은 직선 1.5km까지 매칭 (`match_reason = transfer_list`).
- 이름에 "역이름+역"이 들어간 주차장(예: 일산역의 "일산역")도 직선 1.5km까지 매칭 (`station_name`). 앞에 한글이 붙거나(신방화역) "역사거리"처럼 이어지면 제외.
- 이름에 "환승"이 들어간 주차장은 목록에 없어도 환승주차장으로 표시. 국가철도공단 목록에 경의중앙선·일산선 일부가 없어서다.
- 부설주차장(주차장유형 = 부설)은 매칭은 하되 따로 표시한다. 건물 이용자 전용일 수 있다.
- 규칙으로 못 잡는 예외는 `data/manual/match_overrides.csv`에 적는다 (`include`/`exclude`, 역은 이름+노선, 주차장은 `lot_id`). 적재 때 적용하고, 적용 못 한 줄은 출력에 표시한다. 이 파일은 커밋한다.
- **환승주차장 목록에만 있는 주차장** (`batch/transfer_places.py`, 2026-12-27): 이름으로 전국 주차장과 못 이은 줄(`근처에 이름이 맞는 주차장 없음`)은 적재 때 카카오 로컬 키워드 검색(`category_group_code=PK6` 주차장, 역 반경 1.5km)으로 좌표를 찾는다.
  - 검색어는 주차장명(역 이름이 없으면 `{역}역 ` + 이름, 예: '광명역 A주차장'), 맞는 곳이 없으면 `{역}역 주차장`으로 한 번 더.
  - 결과 이름이 맞아야 받는다: 이름 비교 → 느슨한 비교('역'·괄호·공영·환승 같은 말을 빼고, 예: '방화(서) 공영주차장' = '방화역 서 공영주차장') → 역 이름 + '환승'. 역 이름만 남는 이름('천호역 공영주차장')은 같아야 한다. 가까운 아무 주차장을 고르지 않는다.
  - 찾은 곳 50m 안에 전국 데이터 주차장이 있으면 이름만 다른 같은 주차장으로 보고 잇는다 (`장소 검색 · 같은 자리 주차장`). 없으면 새 주차장(`source = transfer_list`, 면수·운영시간은 목록 값, 기준일은 파일명 날짜, 토요일은 휴일 시간)을 만든다 (`장소 검색 · 새 주차장`).
  - **요금은 단위가 적힌 형식만 읽는다** ('기본 30분 600 / 10분당 200', '500(30분) / 200(10분)', '60분 무료 … 10분마다 300', '무료'·'0'). 목록 대부분인 '800 / 300'처럼 숫자만 있는 칸은 기본·추가 시간 단위를 몰라 짐작하지 않고 '요금 정보 없음'으로 둔다 (원문은 `transfer_fee_note`).
  - 검색 결과는 `data/raw/cache/transfer_places.json`에 저장해 다음 적재 때 다시 쓴다 (커밋하지 않음, `--refresh`로 다시 검색). 2026-12-27 수도권 56줄 중 43줄을 이었고(새 주차장 37, 같은 자리 5), 13줄은 못 찾았다. 못 찾은 줄은 적재 출력에 나온다. 수도권 밖 24줄은 역 데이터가 수도권뿐이라 `역 좌표 없음`으로 남는다.
- 그래도 없는 주차장이나 요금·할인을 정확히 넣고 싶은 주차장은 `data/manual/manual_lots.csv`에 좌표·면수·요금·운영시간을 적어 넣는다 (`lot_id`는 `manual:{id}`). 적재 때 다른 주차장과 똑같이 환승주차장 목록 이름 연결과 역 매칭을 거친다 (이름으로 이어지면 장소 검색을 하지 않는다). `transfer_fee_note`에 '1일 N원'을 쓰면 환승 할인 요금으로 계산하고, 환승주차장 목록 원문보다 이 문구를 우선한다. 이 파일도 커밋한다.
  - 2026-12-27 `GTX-A 대곡역 주차장` (226면, 최초 30분 1,500원 · 10분당 500원 · 1일 15,000원, GTX-A 이용 시 1일 7,500원): 환승주차장 목록에는 있지만 전국 데이터에 없어 대곡역이 후보에서 빠졌다 (실제 등굣길에서 확인). 장소 검색을 만들기 전에 직접 적었고, 할인 요금 때문에 그대로 둔다.
- 서울 실시간 코드는 150m 안 + 이름이 비슷한 전국 주차장에 붙인다. 짝이 없으면 서울 데이터로 따로 넣는다.
- 역 좌표는 역사 중심이라 출입구 기준 도보와 다를 수 있다. 지도 검증 후 계수를 조정한다.

## 기차역 (`batch.rail`, 2027-01-02)

- **좌표**: 카카오 로컬 '기차역' 분류와 DB 지하철역에서 찾고, 이름이 같은 다른 역(밀양 상동 / 부천 상동)은 앞뒤로 서는 역까지의 거리와 걸린 시간으로 가려낸다. 시각표와 맞지 않는 좌표는 버린다.
- **주차장**: 공공데이터에 걸어갈 거리의 30면 이상 주차장도, 이름에 그 역이 들어간 주차장도 없는 기차역(감곡장호원, 안중 …)만 카카오 로컬 '주차장' 분류(PK6)에서 찾는다. 이름이 '그 역 + 주차장'인 곳만 받고('서울역센트럴자이아파트 주차장' 같은 건물은 뺀다), 가까운 아무 주차장을 고르지 않는다. 면수와 요금은 알 수 없어 '요금 정보 없음'이다.
- `batch.load`는 `rail_station` 주차장을 지우지 않지만, 주차장 데이터가 바뀌었으면 `batch.rail`도 다시 돌린다.
- 카카오 결과는 재배포하지 않으므로 `data/raw/cache/rail_*.json`은 커밋하지 않는다.

## 지도 검증 (1단계 완료 기준)

`match_map.html`에서 역 이름을 검색해 확인한다. 우선 볼 역: 운정중앙, 운정, 야당, 대화, 주엽, 일산, 탄현, 금릉.

- 초록 선/점: 도보 거리로 매칭된 주차장
- 주황: 환승주차장 목록으로 매칭
- 보라: 역 이름으로 매칭 (도보 기준 밖)
- 청록: 수동 보정으로 추가
- 속이 빈 점 + 점선: 부설주차장
- 회색: 역 1km 안인데 매칭되지 않은 주차장 → 빠진 게 있으면 기준을 조정
- 왼쪽 "좌표를 못 찾은 환승주차장" 목록 → 이름 정규화나 수동 보정이 필요한 곳
