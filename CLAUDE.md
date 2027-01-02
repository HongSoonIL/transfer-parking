# 대고타 — 환승주차 길찾기 앱

기획과 범위는 docs/PRD.md가 기준이다. 작업 전에 해당 기능 ID(F1~)와 마일스톤을 확인한다.

- app/: Flutter. server/: FastAPI (Python).
- server/engine은 순수 함수 + pytest. 외부 API는 server/adapters에서만 호출.
- 테스트는 data/fixtures의 저장된 응답을 쓴다. 테스트에서 실제 외부 API를 부르지 않는다.
- 비밀 값은 .env. 앱 코드에 API 키를 넣지 않는다.
- 주차 상태는 문구 3단계로만 표시하고 확률·퍼센트는 쓰지 않는다. 모든 결과에 플랜 B를 붙인다.
- 범위 밖의 기능을 만들기 전에 먼저 물어본다.
- 서버 명령은 server/에서 ../.venv/Scripts/python으로 실행한다 (batch.load, batch.collect_live, batch.timetables, batch.ridership, batch.rail, batch.export_map, cli.plan, uvicorn api.main:app, pytest). 원천 데이터와 실행 방법은 docs/data-sources.md, 경로 엔진은 docs/route-engine.md, 앱·HTTP API는 docs/app-mvp.md.
- Flutter는 C:/src/flutter/bin/flutter (PATH에 없음), Android 빌드는 JAVA_HOME을 C:\Users\user\.jdks\openjdk-25.0.2로 잡는다 (Unity JDK는 삭제됨, 2026-12-27 이 JDK로 빌드 확인) (docs/app-mvp.md). 앱 화면은 material_ui 패키지를 import한다.
- 대중교통 경로는 카카오 대중교통(무료 하루 1,000건, 새 검색 1번에 11~14건)이 기본이고 TMAP(무료 하루 10건)은 보조와 고속버스(그중 하루 6건), 지하철 시각표는 DB(TAGO 배치), 기차 시각표도 DB(코레일 공개 파일, batch.rail)다. 카카오 대중교통은 검색 시각을 받지 않아 시간 한정 노선은 파싱 때 거른다. 개발 중 같은 조건을 반복하면 route_cache(카카오 6시간, TMAP 23시간)를 쓴다. TMAP 결과는 약관상 24시간 넘게 저장하지 않고, 카카오 결과는 운영정책상 재배포하지 않는다. data/fixtures/tmap·kakao_transit은 make_fixtures.py로 만든 가짜 응답이고, 실제 응답은 커밋하지 않는다.
