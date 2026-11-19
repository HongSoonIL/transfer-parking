"""공공데이터포털 API.

전국주차장정보표준데이터: 공공데이터포털에서 '활용신청'이 승인돼야 키가 동작한다.
승인 전에는 파일 버전(CSV)을 data/raw/parking/에 두고 쓰면 된다.
"""

from typing import Iterator

from config import env

from .http import ExternalApiError, get_json

PARKING_STD_URL = "http://api.data.go.kr/openapi/tn_pubr_prkplce_info_api"
PAGE = 1000


def iter_parking_standard(max_pages: int | None = None) -> Iterator[list[dict]]:
    key = env("DATA_GO_KR_SERVICE_KEY")
    page = 1
    while True:
        data = get_json(
            PARKING_STD_URL,
            params={"serviceKey": key, "pageNo": page, "numOfRows": PAGE, "type": "json"},
            secret=key,
        )
        response = data.get("response")
        if response is None:
            raise ExternalApiError(str(data)[:300])
        header = response.get("header", {})
        code = header.get("resultCode")
        if code == "03":  # NODATA_ERROR: 마지막 페이지를 넘어감
            return
        if code != "00":
            raise ExternalApiError(f"resultCode={code} {header.get('resultMsg')}")
        body = response.get("body", {})
        items = body.get("items") or []
        if isinstance(items, dict):  # XML→JSON 변환 형태 대비
            items = items.get("item", [])
            items = [items] if isinstance(items, dict) else items
        if not items:
            return
        yield items
        total = int(body.get("totalCount", 0))
        if page * PAGE >= total or (max_pages and page >= max_pages):
            return
        page += 1
