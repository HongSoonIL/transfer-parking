"""한국철도공사 홈페이지의 공개 자료: '열차시각표' 게시판의 시각표·운임 파일.

- 화면: https://www.korail.com/ticket/reserve/train-timeTable (로그인·인증키 없음)
- 목록: GET /com/userBoard.do?schBcid=ticketTable&mode=list → boardList[{bdTitle, bdCodeName, regdt, fileId}]
- 파일: GET /file/cubedata/COMMON/<fileId> (xlsx, 일부 운임표는 옛 xls)
- 예매·열차 조회 화면은 자동 접속을 막아 둔 곳이라 부르지 않는다. 시각표가 바뀔 때 배치(batch.rail)로 한 번만 받는다.
"""

from dataclasses import dataclass
from urllib.parse import quote

from .http import ExternalApiError, get_bytes, get_json

BASE = "https://www.korail.com"
LIST_URL = f"{BASE}/com/userBoard.do"
FILE_URL = f"{BASE}/file/cubedata/COMMON/"
PAGE_URL = f"{BASE}/ticket/reserve/train-timeTable"


@dataclass(frozen=True)
class BoardPost:
    title: str
    kind: str  # 시간표 | 운임 …
    files: tuple[str, ...]


def fetch_board() -> dict:
    return get_json(LIST_URL, params={"schBcid": "ticketTable", "mode": "list", "page": 1, "schStr": "", "bdCode": ""})


def parse_board(raw: dict) -> list[BoardPost]:
    if raw.get("strResult") != "SUCC":
        raise ExternalApiError(f"코레일 시각표 게시판 응답 오류: {raw.get('strResult')}")
    return [BoardPost(" ".join((b.get("bdTitle") or "").split()), b.get("bdCodeName") or "",
                      tuple(b.get("fileId") or ())) for b in raw.get("boardList") or []]


def fetch_file(file_id: str) -> bytes:
    return get_bytes(FILE_URL + quote(file_id))
