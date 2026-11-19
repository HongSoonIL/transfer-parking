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
