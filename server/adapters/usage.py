"""외부 API 하루 호출 상한 (DB api_usage 테이블, 한국 날짜 기준).

공개 서버에서 누가 많이 불러도 무료 한도와 요금을 넘지 않게, 부르기 전에 한 건씩 센다.
DB에 두어 서버를 다시 켜도 이어지고 CLI와 API가 같은 상한을 나눠 쓴다. 실패한 호출도 한도를 쓸 수 있어 함께 센다.
"""

import config

from .http import QuotaExceededError

LABELS = {"kakao_transit": "카카오 대중교통", "tmap_transit": "TMAP 대중교통", "tmap_express": "고속버스",
          "kakao_drive": "자동차 경로", "kakao_local": "장소 검색"}


class DailyUsage:
    def __init__(self, conn, caps: dict[str, int] | None = None):
        self.conn = conn
        self.caps = config.EXTERNAL_DAILY_CAPS if caps is None else caps

    def take(self, provider: str) -> None:
        """한 건을 쓴다. 상한에 닿았으면 QuotaExceededError. 상한이 없는 제공처는 세지 않는다."""
        cap = self.caps.get(provider)
        if cap is None:
            return
        row = None
        if cap > 0:
            # 동시에 들어온 요청도 상한을 넘지 않도록 확인과 증가를 한 문장으로 한다
            row = self.conn.execute(
                "INSERT INTO api_usage (day, provider, calls) "
                "VALUES ((now() AT TIME ZONE 'Asia/Seoul')::date, %s, 1) "
                "ON CONFLICT (day, provider) DO UPDATE SET calls = api_usage.calls + 1 "
                "WHERE api_usage.calls < %s RETURNING calls",
                (provider, cap),
            ).fetchone()
            self.conn.commit()
        if row is None:
            raise QuotaExceededError(f"오늘 {LABELS.get(provider, provider)} 조회 한도를 다 썼어요")
