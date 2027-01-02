"""서버 설정. 비밀 값은 저장소 루트의 .env에서 읽는다.

"초기값"으로 표시된 값은 PRD 계산 로직의 조정 대상 설정값이다.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
OUT_DIR = DATA_DIR / "out"
FIXTURES_DIR = DATA_DIR / "fixtures"
MANUAL_DIR = DATA_DIR / "manual"  # 커밋하는 수동 보정 파일

load_dotenv(REPO_ROOT / ".env")


def env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name}가 .env에 없습니다. docs/setup-keys.md 참고.")
    return value


DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/transfer_parking"
)

# --- 역-주차장 매칭 (PRD 계산 로직 1. 후보 역 선정) ---
MATCH_WALK_LIMIT_M = 500  # 초기값: 역에서 도보 이 거리 안의 주차장만 매칭
WALK_DETOUR_FACTOR = 1.3  # 초기값: 직선거리 → 도보거리 보정 계수
WALK_SPEED_M_PER_MIN = 70  # 초기값: 약 4.2 km/h
# 환승주차장 목록에 역 이름으로 올라 있는 주차장은 이 직선거리까지 매칭을 허용
TRANSFER_LINK_LIMIT_M = 1500

# --- 서울 실시간 수집 ---
SEOUL_LIVE_INTERVAL_SEC = 300  # PRD: 5분

# --- 2단계 경로 엔진 (PRD 계산 로직 1~7). 모두 초기값: 실제 이동으로 확인한 뒤 조정 ---
CANDIDATE_RADIUS_M = 30_000  # 출발지에서 이 직선거리 안의 역만 후보
CANDIDATE_PRECISE_LIMIT = 8  # 직선거리 점수 상위 몇 개를 외부 API로 정밀 계산할지
CANDIDATE_SHOW_LIMIT = 5  # 결과에 보여줄 후보 수
STATION_GROUP_RADIUS_M = 500  # 같은 이름의 역(노선별 행)을 한 후보로 묶는 거리
PARK_MIN = 3  # T_park: 주차에 걸리는 시간
TRANSIT_WAIT_FACTOR = 0.5  # 시각표가 없는 탑승의 대기 = 배차 간격 × 이 값
SUBWAY_DEFAULT_INTERVAL_MIN = 10  # 초기값: 시각표에서 배차 간격을 못 구한 지하철 구간
# 막차 뒤·첫차 전 (2027-01-02). 다니는 시간은 0시 기준 분 (시작, 끝)이고, 끝이 자정을 넘으면 1440보다 크게 적는다
OFF_HOURS_MAX_WAIT_MIN = 60  # 다니지 않는 때라 이보다 오래 기다려야 하는 전철·버스는 탈 수 없는 것으로 본다
SUBWAY_HOURS = (5 * 60 + 30, 24 * 60)  # 시각표를 모르는 전철 (수도권 역의 첫차는 가운데 값이 05:36, 막차는 00:08)
BUS_HOURS = (5 * 60, 24 * 60)  # 심야버스가 아닌 버스 (운행 시간 데이터가 없다)
INTERCITY_BUS_HOURS = (6 * 60, 23 * 60)  # 시외·고속버스
LOT_MIN_CAPACITY = 30  # 이보다 작은 주차장은 대표 주차장으로 고르지 않고 플랜 B로 미룬다
ASSUMED_STAY_MIN = 9 * 60  # 머무는 시간·귀가 예정 시각·1일 요금이 모두 없을 때 주차비 계산에 쓰는 체류 시간
RETURN_BUFFER_MIN = 10  # 귀가 마감에 두는 여유 (PRD 미결 사항: 기본값 미정)
RETURN_PATHS_FOR_LAST_TRAIN = 3  # 막차를 볼 귀가 경로 수 (가장 늦은 막차를 쓴다)
SERVICE_DAY_START_HOUR = 4  # 이 시각 전에 도착지에서 떠나면 전날 밤의 막차·운영 종료로 본다
RETURN_SEARCH_DEFAULT_HOUR = 21  # 머무는 시간도 귀가 예정 시각도 없을 때 귀가 경로를 따로 조회하는 시각
DEST_PARKING_RADIUS_M = 700  # '자가용으로 끝까지'에서 도착지 주차장을 찾는 반경
SHORT_DRIVE_DETOUR = 1.4  # 플랜 B ① 주차장 사이 운전: 직선거리 보정 계수
SHORT_DRIVE_M_PER_MIN = 300  # 플랜 B ① 주차장 사이 운전 속도 (약 18 km/h)
ROUGH_DRIVE_M_PER_MIN = 500  # 플랜 B ② 후보 고르기용 대략 운전 속도 (직선 × SHORT_DRIVE_DETOUR, 약 30 km/h)
DEFAULT_KM_PER_L = 12.0  # CLI 기본 연비 (앱에서는 F2 차량 설정 값)
DEFAULT_FUEL = "gasoline"
# 유가를 불러오지 못했고 받아 둔 값도 없을 때 쓰는 리터당 가격 (2027-01-02 전국 평균 어림)
FUEL_PRICE_FALLBACK = {"gasoline": 1_800, "diesel": 1_790, "lpg": 1_180}

# --- 전철역 말고 다른 환승 지점 (PRD 계산 로직 1·2, 2027-01-02). 모두 초기값 ---
HUB_PRECISE_LIMIT = 3  # 기차역·버스 정류장·고속버스 터미널을 종류마다 몇 곳까지 정밀 계산할지
RAIL_DRIVE_LIMIT = 6  # 기차역은 몇 분 차이로 탈 열차가 달라져, 어림으로 고른 이만큼은 운전 시간을 먼저 정확히 본다
HUB_MIN_FROM_ORIGIN_M = 1_000  # 출발지에서 이보다 가까운 곳은 걸어가면 되므로('대중교통만'과 같다) 환승 지점으로 보지 않는다
HUB_BEHIND_OK_M = 5_000  # 출발지에서 이 안의 기차역·버스 정류장·가장 가까운 전철역은 도착지에서 조금 더 멀어도(뒤쪽이어도) 본다
HUB_MAX_EXTRA_MIN = 30  # 대략 계산한 시간이 자가용·대중교통만 중 빠른 쪽보다 이만큼 넘게 걸리는 기차역은 조회하지 않는다
SEARCH_WORKERS = 6  # 검색 한 번에서 외부 조회를 동시에 몇 개까지 부를지
# 버스 대기: 배차 간격을 모르는 광역급 버스에 더하는 값. 탈 수 있는 노선이 여럿이면 노선 수로 나눈다 (최소 BUS_WAIT_FLOOR_MIN)
EXPRESS_BUS_WAIT_MIN = 10  # 광역·M버스·직행좌석
INTERCITY_BUS_WAIT_MIN = 15  # 시외·고속버스
BUS_WAIT_FLOOR_MIN = 3
# 시내·마을버스는 대기를 몰라 시간에 넣지 않는다. 경로끼리 고를 때만 버스마다 이만큼 불리하게 본다 (화면 시간은 그대로)
UNKNOWN_BUS_WAIT_MIN = 10

BUS_HUB_MIN_RIDE_MIN = 15  # 광역급 버스를 이만큼은 타야 환승 지점으로 본다 (서울 안 짧은 구간을 거른다)
BUS_HUB_SAME_STOP_M = 300  # 이름이 같고 이 안에 있으면 같은 정류장
EXPRESS_BUS_MIN_DISTANCE_M = 45_000  # 출발지-도착지 직선거리가 이 이상일 때만 TMAP으로 고속버스를 찾는다 (무료 하루 10건)
RAIL_BOARDING_MIN = 5  # 기차역에 닿은 뒤 승강장까지 가는 여유
RAIL_MAX_WAIT_MIN = 180  # 이보다 오래 기다려야 하는 열차는 탈 수 없는 것으로 본다 (막차가 끊긴 뒤 다음 날 첫차 등)
RAIL_TRANSFER_MIN = 7  # 기차에서 내려 전철·버스로 갈아타는 시간
RAIL_ARRIVALS = 2  # 기차역마다 내릴 역을 도착지까지 대략 빠른 순으로 몇 곳까지 볼지
RAIL_WALK_TO_DEST_M = 1_000  # 내린 역에서 도착지가 이 안이면 대중교통을 찾지 않고 걷는다
RAIL_ONWARD_M_PER_MIN = 350  # 내린 역에서 도착지까지 대략 속도 (직선거리 기준, 대기 포함 약 21 km/h). 후보 고르기용
RAIL_ACCESS_RADIUS_M = 15_000  # '대중교통만': 이 안의 기차역까지 대중교통으로 가서 기차를 타는 길도 본다
RAIL_ACCESS_M_PER_MIN = 200  # 그 기차역까지 대략 속도 (직선거리 기준, 약 12 km/h). 후보 고르기용

# 외부 API 캐시 (PRD 호출량 줄이기). 각 서비스 약관의 결과 저장 허용 여부를 따른다.
CACHE_GRID_DEG = 0.002  # 약 200m 격자
CACHE_TTL_DRIVE_NOW_MIN = 15  # 지금 출발 (실시간 교통)
CACHE_TTL_DRIVE_FUTURE_H = 24  # 미래 출발 (예측 교통)
CACHE_TTL_TRANSIT_H = 23  # TMAP(보조) 약관: 결과를 저장 후 24시간 넘게 쓸 수 없다
# 카카오 대중교통(기본) 운영정책: 캐시는 사용자 환경 개선 목적으로만, 최신 데이터로 유지. 정해진 기간이 없어 짧게 둔다
CACHE_TTL_KAKAO_TRANSIT_H = 6
# 카카오 대중교통은 검색 시각을 받지 않아 시간 한정 노선을 우리가 거른다: '(심야)' 버스는 이 시각 사이에만 탄다
NIGHT_BUS_START_H = 23
NIGHT_BUS_END_H = 5
# '(출근)'·'(퇴근)'·'(평일 출퇴근)' 버스를 타는 것으로 보는 시각 (시작 시 이상, 끝 시 미만)
COMMUTE_MORNING_H = (5, 10)
COMMUTE_EVENING_H = (16, 22)
TRANSIT_WALK_GAP_MIN_M = 30  # 카카오 경로의 처음·마지막 도보: 좌표 차이가 이보다 작으면 도보 구간을 넣지 않는다
TRANSIT_SEARCH_SLOT_MIN = 60  # 대중교통 검색 시각을 이 단위로 내려 같은 시간대 검색은 캐시를 함께 쓴다
CACHE_TTL_FUEL_H = 12
# --- 주차 상태 문구 3단계 (PRD 계산 로직 5). 모두 초기값: 서울 실시간을 몇 주 모은 뒤 정한다 (PRD 미결) ---
# 실시간 기준값 두 개는 2026-12-21 확정: 서울 실시간 4주(11-20~12-19, 68곳) 백테스트에서
# 여유 판정 뒤 도착 때 실제 0면 0.2%, 혼잡 판정 뒤 실제 0면 51%·5% 미만 81% (docs/route-engine.md)
PARKING_RELAXED_RATIO = 0.2  # 도착 때 빈 면이 주차면수의 이만큼 이상이면 여유
PARKING_CROWDED_RATIO = 0.05  # 지금 빈 면이 주차면수의 이만큼 미만이면 혼잡 ('지금 거의 찼어요')
# 멈춘 센서: 최근 며칠 동안 빈 면 값이 몇 가지뿐이면 실시간을 쓰지 않는다 (109곳 중 41곳이 4주 내내 1~3가지).
# 7일·2가지면 멈춘 곳을 놓치는 경우 2.4%, 정상인 곳이 걸리는 경우 0.4% (그것도 실제로 14일 멈췄던 구간)
PARKING_STUCK_DAYS = 7
PARKING_STUCK_MAX_DISTINCT = 2  # 이 수 이하면 멈춘 것으로 본다
PARKING_STUCK_MIN_RECORDS = 288  # 기록이 이보다 적으면(수집 하루치 미만) 판단하지 않는다
PARKING_LIVE_FRESH_MIN = 30  # 실시간 기록이 이보다 오래됐으면 쓰지 않는다 (수집기를 켜 두지 않은 경우)
PARKING_LIVE_LOOKAHEAD_MIN = 60  # 차는 속도를 모를 때 지금 빈 면으로 말할 수 있는 도착까지 시간
PARKING_FILL_HISTORY_DAYS = 28  # 차는 속도를 볼 실시간 기록 기간
PARKING_FILL_MIN_PAIRS = 6  # 차는 속도를 믿을 최소 기록 쌍 수
# 실시간 없는 곳: 첫차부터 도착 시각까지 역 누적 승차(하루 평균) / 주차면수.
# 2026-10 기준 9시: 월롱 1.2, 운정 6.2, 탄현 15.6, 삼송 41.5 (대표 주차장 면수 기준)
PARKING_RIDERS_PER_SPACE_RELAXED = 3.0
PARKING_RIDERS_PER_SPACE_CROWDED = 15.0

# F8 '자리 없어요': POST /plans 결과를 replan까지 메모리에 둔다. TMAP(보조) 결과가 들어 있을 수 있어 24시간보다 짧게.
PLAN_STORE_TTL_H = 12
PLAN_STORE_MAX = 200
REPLAN_EARLY_MIN = 60  # 떠날 시각보다 이만큼 넘게 일찍 누르면 미리 눌러 본 것으로 보고 계획한 시각으로 계산한다

# --- API 보호 (api/guard.py, adapters/usage.py). 공개 주소로 열 때 쓴다. 횟수는 모두 초기값 ---
APP_TOKEN = os.environ.get("APP_TOKEN", "").strip()  # 앱이 X-App-Token으로 보내는 값. 비우면 검사하지 않는다 (PC 개발용)
# 접속 주소(IP)마다 [(횟수, 초)]. 통신사 망은 여러 사람이 주소 하나를 같이 써서 넉넉하게 둔다
RATE_LIMITS = {
    "plans": [(20, 600), (100, 86_400)],  # 새 검색 1번에 외부 호출 약 20건. 정렬 변경도 1번으로 센다
    "places": [(60, 60)],  # 글자를 칠 때마다 부른다
    "light": [(60, 60)],  # replan·주차장 상세
}
# 외부 API 하루 상한 (한국 날짜). 캐시로 끝난 조회는 세지 않는다
EXTERNAL_DAILY_CAPS = {
    "kakao_transit": 900,  # 무료 하루 1,000건
    "tmap_transit": 10,  # 무료 하루 10건, 넘으면 건당 요금
    "tmap_express": 6,  # 위 10건 중 고속버스 조회에 쓸 수 있는 몫 (나머지는 카카오 보조·막차 조회용)
    "kakao_drive": 2_000,
    "kakao_local": 3_000,
}
