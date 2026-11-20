# 0단계: API 키 발급 체크리스트

발급한 키는 저장소 루트의 `.env`에만 넣는다 (`.env.example`을 복사). 앱 코드에는 넣지 않는다.

| 상태 | 서비스 | 용도 (PRD) | `.env` 변수 |
|---|---|---|---|
| [ ] | 카카오 디벨로퍼스 | 자동차 길찾기(카카오모빌리티), 장소 검색(카카오 로컬) | `KAKAO_REST_API_KEY` |
| [ ] | TMAP 대중교통 (SK open API) | 대중교통 경로·요금 (7번) | `TMAP_APP_KEY` |
| [ ] | 서울 열린데이터광장 | 공영주차장 실시간 빈자리 | `SEOUL_OPEN_API_KEY` |
| [ ] | 공공데이터포털 | 전국주차장정보표준데이터, 승하차 인원, 환승주차장, 지하철 시각표(8번) | `DATA_GO_KR_SERVICE_KEY` |
| [ ] | 오피넷(한국석유공사) | 시군구별 평균 유가 | `OPINET_API_KEY` |

## 1. 카카오 디벨로퍼스 — developers.kakao.com

1. 로그인 → 내 애플리케이션 → 애플리케이션 추가 (이름은 가칭으로).
2. 앱 키에서 **REST API 키**를 복사 → `KAKAO_REST_API_KEY`.
3. 같은 키로 카카오 로컬 API(장소 검색)와 카카오모빌리티 길찾기 API를 함께 쓴다.
4. 카카오모빌리티 길찾기는 앱 설정에서 사용 설정이 필요한지 콘솔에서 확인한다.
   - 카카오 로컬(장소 검색)은 **제품 설정 > 카카오맵 > 사용 설정 ON**이 필요하다. 꺼져 있으면 `App disabled OPEN_MAP_AND_LOCAL service` (2026-11-19 확인: 꺼져 있음).
5. 무료 쿼터는 **개발자 계정당 첫 번째 앱에만** 주어지므로, 이 앱을 첫 앱으로 쓰거나 기존 앱을 재사용한다.
6. 앱에서 카카오내비를 부르는 방법은 아래 9번을 본다 (네이티브 앱 키와 플랫폼 등록이 필요하다).

## 2. ODsay LAB — lab.odsay.com (더 이상 쓰지 않음)

2026-11-19에 대중교통 경로는 TMAP(7번), 지하철 시각표는 TAGO(8번)로 바꿨다. 무료 하루 30건으로는 검색 1번(약 25~30건)도 어려웠다. 아래는 기록용.

1. 회원가입 → 애플리케이션 등록.
2. 플랫폼은 **Server**를 선택하고, 서버 IP를 등록한다 (개발 중에는 로컬 PC의 공인 IP).
3. 발급된 키 → `ODSAY_API_KEY`.
4. 확인할 것 (PRD 미결 사항): 공식 요금제·일일 무료 호출 수, 막차 조회 지원 범위. 확인 결과는 PRD 미결 사항에 기록한다.

## 3. 서울 열린데이터광장 — data.seoul.go.kr

1. 회원가입 → 인증키 신청 (일반 인증키, 용도: 개인 프로젝트).
2. 발급 키 → `SEOUL_OPEN_API_KEY`.
3. 데이터셋 "서울시 시영주차장 실시간 주차대수 정보" (또는 공영주차장 실시간 정보)에서 샘플 호출이 되는지 확인한다.

## 4. 공공데이터포털 — data.go.kr

1. 회원가입 → 아래 데이터 각각 **활용신청** (대부분 자동 승인, 반영까지 최대 1~2시간).
   - 전국주차장정보표준데이터
   - 국가철도공단 환승주차장 (파일 데이터면 신청 없이 다운로드)
   - 역별·시간대별 승하차 인원 (노선·운영기관별로 나뉘어 있음: 서울교통공사, 코레일 등)
2. 마이페이지의 **일반 인증키(Decoding)** → `DATA_GO_KR_SERVICE_KEY`.
3. 확인할 것 (PRD 미결 사항): 승하차 인원 데이터에 코레일 구간(경의중앙선 등)이 포함되는지.

## 5. 오피넷 — opinet.co.kr

1. 오피넷 → 유가 API 메뉴 → 무료 API 키 신청.
2. 발급 키 → `OPINET_API_KEY`.

## 6. 네이버 클라우드 플랫폼 Maps — ncloud.com (3단계 앱 지도)

1. 콘솔 → AI·NAVER API(또는 Maps) → Application 등록 → **Dynamic Map** 선택.
2. 서비스 환경에 Android 패키지 이름 `kr.transferparking.transfer_parking`, iOS Bundle ID `kr.transferparking.transferParking`를 등록한다.
3. 발급된 **Client ID**를 앱 빌드 때 `--dart-define=NAVER_MAP_CLIENT_ID=...`로 넣는다 (`app/README.md`). 이 값은 패키지 이름으로 제한되는 지도 SDK 식별자라 `.env`가 아니라 앱 빌드 인자로 넣고, 저장소에는 커밋하지 않는다.
4. 키가 없어도 앱은 돌아가고, 경로 상세의 지도 자리에 안내 문구만 나온다.

## 7. TMAP 대중교통 API — openapi.sk.com (대중교통 경로, ODsay 대체)

1. SK open API(https://openapi.sk.com)에 T 아이디로 가입한다 (개인회원).
2. 대시보드 > 앱 > 앱 만들기 → 발급된 **appKey** → `.env`의 `TMAP_APP_KEY`.
3. 상품에서 **TMAP 대중교통**을 찾아 **종량제**로 사용 신청한다 (건당 0.88원, 후불, 결제 정보 등록 필요). 무료는 일 10건이라 개발에도 부족하다.
4. 약관: 결과를 저장 후 24시간 넘게 쓸 수 없다. 서버 캐시는 24시간 미만으로 둔다.

## 8. TAGO 지하철 시각표 — 공공데이터포털 (막차·첫 열차 대기)

1. 공공데이터포털에서 **국토교통부_(TAGO)_지하철정보**(https://www.data.go.kr/data/15098554/openapi.do)를 활용신청한다 (자동승인, 무료, 개발계정 10,000건).
2. 키는 4번의 `DATA_GO_KR_SERVICE_KEY`를 그대로 쓴다. 포털의 Encoding 키(`%`가 섞인 값)를 넣었어도 `adapters/tago.py`가 한 번 디코딩해서 보낸다. 디코딩하지 않고 보내면 신청이 돼 있어도 `SERVICE_KEY_IS_NOT_REGISTERED_ERROR`가 난다.

## 9. 카카오내비 SDK — 앱에서 카카오내비 호출 (F7)

1. 1번에서 만든 같은 애플리케이션의 **앱 키**에서 **네이티브 앱 키**를 확인한다 (REST API 키와 다르다).
2. **플랫폼 > Android**에 패키지명 `kr.transferparking.transfer_parking`과 **키 해시**를 등록한다. 개발용(debug) 키 해시는 Git Bash에서:
   `keytool -exportcert -alias androiddebugkey -keystore ~/.android/debug.keystore -storepass android | openssl sha1 -binary | openssl base64`
   릴리스 서명을 쓰게 되면 그 키의 해시도 추가한다.
3. 카카오 디벨로퍼스의 제품 설정에 카카오내비 항목이 있으면 사용 설정을 켠다 (콘솔 화면은 바뀔 수 있어 공식 문서 확인).
4. 빌드 때 `--dart-define=KAKAO_NATIVE_APP_KEY=...`로 넣는다. 네이버 지도 Client ID처럼 패키지명·키 해시로 제한되는 공개 식별자라 앱에 들어가도 되지만 저장소에는 커밋하지 않는다.
5. 폰에 카카오내비 앱이 설치돼 있어야 한다. 없으면 앱이 스토어로 보낸다.

## 완료 확인

- [ ] `.env`에 다섯 개 키가 채워져 있다.
- [ ] `git status`에 `.env`가 보이지 않는다 (`.gitignore` 적용 확인).
