# 앱 MVP 작업 메모 (3·4단계)

PRD "개발 로드맵 3. 앱 MVP"(화면 F1~F6, 외부 내비 F7, 서버 연결)와 "4. 플랜 B·알림"(F8, F9, 주차 문구 3단계)의 구현 메모. 3단계 완료 기준은 **폰으로 출발부터 도착까지 한 번 완주**, 4단계는 **만차 때 플랜 B로 이어짐**이다.

## 실행

### 1) 서버 (PC)

```powershell
cd server
..\.venv\Scripts\python -m pip install -r requirements-dev.txt   # fastapi, uvicorn 추가됨
..\.venv\Scripts\python -m uvicorn api.main:app --host 0.0.0.0 --port 8000
```

- 폰에서 붙으려면 `--host 0.0.0.0`으로 띄우고, 폰과 PC를 같은 Wi-Fi에 둔다. 처음 실행 때 Windows 방화벽이 Python 허용을 물으면 **개인 네트워크**를 허용한다.
- PC의 IP는 `ipconfig`의 IPv4 주소 (예: `192.168.0.10`). 브라우저에서 `http://<IP>:8000/docs`가 열리면 준비된 것이다.
- 로그에 요청마다 `외부 호출 N건 · 캐시 M건`이 찍힌다. 대중교통은 카카오(무료 하루 1,000건, 새 검색 1번에 11~14건)가 기본, TMAP(하루 10건)이 보조·고속버스용이다 (docs/route-engine.md).

### 2) 앱 (Flutter)

Flutter SDK는 `C:\src\flutter`에 설치했다 (PATH에는 없음). JDK는 `C:\Users\user\.jdks\openjdk-25.0.2`를 쓴다 (예전에 쓰던 Unity의 OpenJDK 17은 Unity 삭제로 사라졌다. 2026-12-27 JDK 25로 release APK 빌드를 확인했다).

```powershell
$env:JAVA_HOME = "C:\Users\user\.jdks\openjdk-25.0.2"
cd app
Copy-Item dart_defines.example.json dart_defines.json   # 처음 한 번. 값을 채운다 (커밋하지 않음)
C:\src\flutter\bin\flutter run --dart-define-from-file=dart_defines.json
C:\src\flutter\bin\flutter build apk --release --split-per-abi --dart-define-from-file=dart_defines.json   # 폰에 설치할 APK
C:\src\flutter\bin\flutter test       # 앱 단위·위젯 테스트 (서버 불필요)
C:\src\flutter\bin\flutter analyze
```

- `API_BASE_URL`에 Tailscale 주소(3번)를 넣어 빌드하면 앱에서 서버 주소를 입력하지 않아도 된다. **배포용(release) 앱은 이 값만 쓰고** 설정에 서버 주소 칸이 없으며, 예전에 저장한 주소도 무시한다. 개발용(debug·profile) 앱은 저장된 주소가 먼저이고, 비우고 저장하면 기본값으로 돌아간다.
- `API_BASE_URL`을 안 넣으면 Android 에뮬레이터용 `http://10.0.2.2:8000`. 개발용 앱은 **설정** 화면에서도 바꿀 수 있다 (기기에 저장).
- `NAVER_MAP_CLIENT_ID` 발급은 `docs/setup-keys.md` 6번. 없으면 지도 자리에 안내 문구만 나온다.
- `KAKAO_NATIVE_APP_KEY` 발급과 플랫폼 등록은 `docs/setup-keys.md` 9번. 없으면 카카오내비가 선택지에서 빠진다.
- 폰은 USB 디버깅을 켜고 연결하면 `flutter run`이 바로 설치한다.

### 3) 밖에서 접속 (Tailscale)

혼자 실사용하는 동안은 PC 서버를 Tailscale로 연결한다. 내 계정에 로그인한 기기만 붙을 수 있다. **API에 인증과 호출 제한이 없으므로 Cloudflare Tunnel, Tailscale Funnel, 공유기 포트 개방으로 공개하지 않는다** (카카오 하루 한도가 검색 약 60~80번이면 끝난다). 다른 사람도 쓰게 되면 인증과 호출 제한을 먼저 넣고 클라우드(서울 리전)로 옮긴다.

1. PC와 폰에 Tailscale을 설치하고 같은 계정으로 로그인한다. PC 트레이 메뉴 Preferences에서 **Run unattended**를 켠다 (또는 `tailscale set --unattended=true`). 꺼져 있으면 트레이 앱이 닫힐 때 접속이 끊긴다.
2. API 서버와 실시간 수집기를 로그인 때 자동으로 켜지게 등록한다 (저장소 루트에서, 관리자 권한 불필요).

   ```powershell
   powershell -ExecutionPolicy Bypass -File server\scripts\autostart.ps1 install
   ```

   `install` 대신 `status`(상태와 앱에 넣을 주소), `stop`, `start`, `uninstall`을 쓸 수 있다. 서버 코드를 고친 뒤에는 `stop` → `start`. 서버를 직접 띄울 때는 8000 포트가 겹치지 않게 먼저 `stop`.
3. `status`가 알려 준 `http://100.x.x.x:8000`을 `app/dart_defines.json`의 `API_BASE_URL`에 넣고 빌드해 설치한다 (시험용이다. 배포용 앱에는 https:// 주소를 넣는다, docs/deploy.md). 집에서도 같은 주소를 쓴다.
4. 폰의 Wi-Fi를 끄고 브라우저에서 `http://100.x.x.x:8000/health`가 열리는지 본다.

- 주소는 `http://`지만 기기 사이 통신은 Tailscale이 암호화한다.
- 프로그램이 죽으면 10초 뒤 다시 켜진다. 로그는 `data/out/logs/api.log`, `collector.log`.
- PC가 절전에 들어가면 접속과 수집이 모두 끊긴다. 전원을 연결해 두고, 전원 연결 중 덮개를 닫을 때의 동작을 "아무 것도 안 함"으로 둔다 (`powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0` 후 `powercfg /setactive SCHEME_CURRENT`). 배터리로 쓸 때는 절전된다. 재부팅하면 **Windows에 로그인해야** 다시 켜진다.
- 폰에서 안 열리면: 두 기기의 Tailscale 연결 → `status` → Windows 방화벽의 Python 허용 순서로 본다. 안드로이드는 VPN을 하나만 켤 수 있어 다른 VPN과 같이 쓸 수 없다.

### 4) API 보호 (공개 주소로 열 때)

런칭 전 테스트는 AWS 무료 계정의 서버(공개 HTTPS 주소)를 쓴다 (2026-12-29에 정한 Oracle 계획을 바꿈, docs/deploy.md). 공개 주소는 누구나 부를 수 있어 세 가지로 막는다. `/health`만 열려 있다.

| 보호 | 내용 | 위치 |
|---|---|---|
| 앱 토큰 | `X-App-Token`이 서버 `.env`의 `APP_TOKEN`과 다르면 401. API 문서 화면(`/docs`)도 닫는다 | `server/api/guard.py` |
| 호출 제한 | 접속 주소마다 `/plans` 10분 20번·하루 100번, `/places` 1분 60번, 나머지 1분 60번. 넘으면 429 | `config.RATE_LIMITS` |
| 외부 API 하루 상한 | 카카오 대중교통 900 · TMAP 10(그중 고속버스 6) · 자동차 경로 2,000 · 장소 검색 3,000건 (한국 날짜). 넘으면 부르지 않고 캐시만 쓴다 | `server/adapters/usage.py`, `config.EXTERNAL_DAILY_CAPS` |

- 서버를 올리는 순서는 docs/deploy.md.
- 켜는 방법: `python -c "import secrets; print(secrets.token_urlsafe(32))"`로 만든 값을 서버 `.env`의 `APP_TOKEN`과 앱 `dart_defines.json`의 `APP_TOKEN`에 똑같이 넣고, 서버를 다시 켜고 앱을 새로 빌드한다.
- `APP_TOKEN`을 비우면 토큰 검사만 꺼진다 (PC 개발용). 호출 제한과 하루 상한은 항상 적용된다.
- 토큰은 앱에서 꺼내 볼 수 있다. 실제로 한도를 지키는 것은 호출 제한과 하루 상한이다.
- 호출 제한은 메모리에 있어 서버 프로세스가 하나일 때만 맞다. 프록시 뒤에서는 `uvicorn --proxy-headers --forwarded-allow-ips <프록시 주소>`로 실제 접속 주소를 받아야 한다. 안 하면 모든 사용자가 한 사람으로 묶인다.

## 구조

| 위치 | 하는 일 |
|---|---|
| `server/api/main.py` | FastAPI 라우트: `GET /health`, `GET /places`, `POST /plans`, `POST /plans/{id}/replan`, `GET /parking/{lot_id}` |
| `server/service/plan_store.py` | replan까지 계획을 들고 있는 메모리 보관소 (12시간) |
| `server/api/serialize.py` | `PlanResult` → 앱 JSON (숫자 + 서버 지식이 필요한 문구: 요금 규칙, 운영시간, 마감 근거, 타임라인) |
| `server/service/present.py` | CLI와 API가 같이 쓰는 화면 문구 (CLI에서 옮김) |
| `app/lib/api.dart` · `models.dart` | 서버 호출과 응답 모델 |
| `app/lib/advice.dart` | 환승하지 않는 쪽이 나을 때의 안내와, 환승 경로가 없을 때의 까닭 (서버가 준 분·원만 비교하는 순수 함수) |
| `app/lib/settings.dart` | 기기 저장: 연비·유종(F2), 서버 주소, 자주 쓰는 내비, 귀가 알림 시간(F9) |
| `app/lib/alarm.dart` | F9 귀가 마감 로컬 알림 (flutter_local_notifications, Asia/Seoul 기준 예약) |
| `app/lib/navigation.dart` | F7 티맵·네이버 지도 URL Scheme, 없으면 스토어 |
| `app/lib/screens/` | 검색(F1) · 장소 검색 · 결과 목록(F3~F5) · 경로 상세(F6~F9) · 설정(F2·F9) |
| `app/lib/widgets/route_map.dart` | 네이버 지도: 주차장 · 역 · 플랜 B 주차장 |
| `app/lib/widgets/baseline_card.dart` | '자가용으로 끝까지'·'대중교통만'을 환승 경로처럼 크게 보여주는 카드 |

## 정한 것

- **API 응답은 숫자 위주**로 주고, 앱은 분·원 형식만 맞춘다. 요금 규칙·운영시간·귀가 마감 근거처럼 서버 데이터로만 만들 수 있는 문장만 서버가 만든다.
- **시각은 한국 시간 `YYYY-MM-DDTHH:MM`** (시간대 표기 없음). 시간대가 붙어 오면 서버가 한국 시간으로 바꾼다.
- **정렬(F5)을 바꾸면 다시 요청**한다. 서버가 정렬마다 상위 5개를 다시 고르기 때문이다. 같은 조건이라 외부 호출은 캐시로 끝나고, 앱은 정렬별 결과를 기억한다.
- **머무는 시간(F1)**: 검색 화면에서 30분 단위로 고른다 (30분~24시간). 귀가 예정 시각과 둘 중 하나만 쓰고, 하나를 고르면 다른 하나는 지워진다. 요청의 `stay_min`(분)이다. 서버를 먼저 올려야 한다 (예전 서버는 이 값을 무시한다).
- **장소 검색(F1)**: DB 역 이름 부분 검색 + 카카오 로컬. 카카오 로컬이 꺼져 있으면(2단계 메모) 역만 나오고 안내 문구를 붙인다. `위도,경도`도 직접 받는다.
- **장소 검색 화면** (2027-01-02): 글자를 넣는 동안 `AppBar.bottom`을 바꾸면 입력 칸이 다시 만들어져 **조합 중이던 한글이 지워진다** ('중앙'을 찾은 뒤 '대'를 치면 'ㄷㅐ'만 남았다). 그래서 아래쪽에는 늘 같은 2px 자리를 두고 로딩 줄만 그 안에서 켜고 끈다. 끝에 남은 낱자('중앙ㄷ')는 빼고 찾고, 같은 말은 다시 묻지 않는다. 이름이 똑같은 역이 먼저 나온다.
- **검색 전에 거르는 것**: 출발지와 도착지가 50m 안이면, 고른 출발 시각이 10분 넘게 지났으면, 귀가 예정 시각이 출발보다 빠르면 찾지 않고 바로 알려준다. 이미 지난 시각을 고르면 '지금 출발'로 바꾸고 그렇다고 알린다 (오전·오후를 헷갈린 경우).
- **기본 위젯의 글자**: 날짜·시각 고르기가 기기 언어와 상관없이 한국어로 나오게 `GlobalMaterialLocalizations`와 `supportedLocales: [ko]`를 넣었다.
- **환승하지 않는 쪽이 나을 때** (PRD 계산 로직 4, `advice.dart`): 앱이 계산한다. 서버를 새로 올리지 않아도 되고, 예전 서버의 응답에도 나온다.
  - 대중교통만이 모든 환승 경로보다 빠르면 결과 맨 위에서 고깔이가 말하고 **1순위 카드**로 올린다. 저렴한 순에서는 요금도 가장 쌀 때만 1순위로 올린다.
  - 운전이 대중교통만보다도 3분 넘게 빠르면 '갈아타지 않는 게 더 빨라요'라고 하고 세 경로의 시간을 나란히 적는다.
  - 끝까지 운전하는 게 가장 싼 환승 경로보다 500원 넘게 싸면 얼마를 아끼고 얼마나 더 걸리는지 적는다.
  - 환승 경로가 없으면 까닭(더 비쌈 · 주차장 없음 · 막차 · 조회 실패 · 한도)을 적고 두 경로를 큰 카드로 보여준다. 정렬 버튼은 그대로 두고 카드 순서를 바꾼다.
- **'자가용보다 N분 빠름 · N원 저렴'**: 결과 카드에서 비교 기준 대비 차이를 한 줄로 보여준다 (3분·500원 미만 차이는 '비슷해요').
- **비교 기준 상세 (F4)**: '자가용으로 끝까지'·'대중교통만' 칸을 누르면 `BaselineScreen`이 경로 상세와 같은 세로 노선도로 보여준다. 응답의 `baselines[].route`(timeline·drive·transit·lot·cost·deadline·plan_b·warnings)를 쓴다. 자가용은 운전 → 도착지 주차장(P) → 도보와 주차장 요금, 플랜 B(도착지 다른 주차장), 대중교통만은 노선별 구간과 요금이다. 도착지 주차장이 돌아올 때보다 일찍 닫으면 '확인할 점'에 환승 카드와 같은 경고를 적는다 (2027-01-02, 서버가 `warnings`로 준다). 운전 안내 버튼은 두지 않았다 (비교용).
- **버스 색**: 서버가 주는 `bus_type`으로 고른다 (`ui/lines.dart`의 `busColors`). 서울 간선 파랑 · 지선 초록 · 순환 노랑 · 마을 연두, 경기 일반 초록 · 좌석 하늘 · 마을 노랑, 직행좌석·광역·M버스 빨강, 시외·고속버스 보라. 종류를 모르면 기본 파랑. 기차는 종류(KTX·SRT·ITX·무궁화)마다 색이 다르다.
- **전철역 말고 다른 환승 지점** (2027-01-02): 응답의 `station.kind`(`subway`·`rail`·`bus_stop`·`terminal`)와 `station.label`('평택역', '진위역 정류장')로 이름을 쓴다. 구간마다 `steps[].wait_min`(기다리는 시간), 기차는 `depart_at`·`arrive_at`, 요금을 모르면 `missing_label`('시외버스 요금 별도')이 온다. 이 값이 없는 예전 서버의 응답도 그대로 읽는다 (`test/fixtures/plan_response.json`이 예전 응답, `plan_hubs_response.json`이 새 응답).
- **지도 핀**: `assets/pin.png`(검은 핀, 흰 테두리)에 `iconTintColor`로 색을 더한다. 네이버 지도의 색 입히기는 더하기 방식이라 기본 초록 핀에 입히면 파랑·주황이 나오지 않는다. 검은 그림이어야 고른 색이 그대로 나온다.
- **외부 내비(F7)**: 티맵 `tmap://route?rGoName&rGoX&rGoY`, 네이버 지도 `nmap://route/car?dlat&dlng&dname&appname`. 앱이 없으면 스토어. **카카오내비**는 URL Scheme이 없어 카카오 SDK(`NaviApi.navigate`, WGS84 좌표)로 부른다. 카카오내비 앱이 설치돼 있어야 하고(`isKakaoNaviInstalled`), 없거나 SDK가 실패하면 스토어로 보낸다. 네이티브 앱 키가 없는 빌드에서는 선택지에 나오지 않고, 키 없이 저장된 카카오 선택은 다시 묻는다. 매번 묻거나, 고른 앱을 기억한다(설정에서 변경).
- **개발용 HTTP 허용**: 서버가 PC의 `http://` 주소라 Android `usesCleartextTraffic`(debug·profile 빌드만), iOS `NSAllowsLocalNetworking`을 켰다. Android 설정은 Dart 통신(서버 호출)을 막지 않으므로, 배포용은 `API_BASE_URL`에 `https://` 주소를 넣어야 한다.
- **앱 이름·아이콘**: 홈 화면 이름은 '대고타' (Android `android:label`, iOS `CFBundleDisplayName`). 아이콘 원본은 `app/branding/icon_background.svg`·`icon_foreground.svg`이고, 고친 뒤 `python app/branding/make_icons.py`(Pillow·Chrome 필요)로 Android·iOS·스토어용 PNG를 다시 만든다. 알림 아이콘은 흰 실루엣 `drawable/ic_stat_gokkal.xml`을 따로 쓴다.

## 4단계에서 정한 것

- **자리 없어요(F8)**: 상세 화면 아래 버튼. 내비 앱이 실제로 열렸을 때만 '내비를 다시 열었어요'라고 한다 (앱이 없어 스토어로 가거나 고르지 않고 닫으면 말하지 않는다). 누르면 지금 안내 중인 주차장을 '자리 없음'으로 서버(replan)에 보내고, 받은 곳으로 내비를 바로 다시 부른다. 위에 '플랜 B로 바꿨어요' 카드(추가 시간·귀가 마감·자리 없던 곳)가 뜨고, 주차장·플랜 B·귀가 마감 칸이 바뀐 곳 기준으로 바뀐다. 구간·비용은 처음 계획 기준이라고 적는다. 다시 누르면 그다음 플랜 B. 더 없으면 버튼이 꺼진다.
- 서버에 계획이 없거나(재시작·12시간) 연결이 안 되면 **처음 받은 플랜 B로 안내**한다 (처음 대표 주차장에서 한 번만).
- 플랜 B가 '자가용으로 끝까지'면 도착지 주차장 좌표가 응답에 들어가 지도에 표시하고 그곳으로 안내한다.
- **귀가 알림(F9)**: 운전 안내를 시작하면 귀가 마감 30분 전(설정에서 10·20·30·45·60분, 자동 끄기 가능) 알림을 맞춘다. 상세의 귀가 마감 칸에서 켜고 끄거나 시간을 바꾼다. 플랜 B로 바꾸면 바뀐 마감으로 다시 맞춘다. 알림은 하나만 둔다. 이미 알림 시각이 지났으면 맞추지 않고 이유를 보여준다. 화면에서 직접 끈 알림은 운전 안내를 다시 시작해도 켜지 않는다. 24시간 주차장에 두고 운전해서 돌아오면 마감이 없으므로 알림도 없다. 저녁에 나서서 마감이 도착하기도 전에 지나는 곳은 알림을 맞추지 않고, 카드와 상세에 '도착하기 전에 귀가 마감이 지나요'라고 적는다 (2027-01-02, 20:30에 떠나는데 '18:20까지 출발하세요'라고 나왔다). 플랜 B로 바꾼 뒤의 도착 시각은 처음 계획의 도착 시각에 추가 시간을 더해 본다.
- Android: 알림 권한(13+)을 묻고, 정확한 알람 권한이 없으면 설정 화면을 연다. 이 화면은 **처음 한 번과 알림 스위치를 직접 켤 때만** 연다 (자리가 없어 급할 때마다 뜨면 안 된다, 2027-01-02). 허용하지 않으면 정확하지 않은 알림으로 맞추는데, Android 12부터는 [최대 1시간 늦게 올 수 있다](https://developer.android.com/develop/background-work/services/alarms). 30분 전 알림이 마감 뒤에 올 수도 있어서 마감 칸에 그렇게 적는다. `flutter_local_notifications` 23이 compileSdk 37과 desugaring을 요구해 `android/app/build.gradle.kts`에 넣었다.
- **주차 상태 문구(3단계)**: 결과 카드에 한 줄, 상세 주차장 칸에 문구 + 근거(실시간이면 'HH:MM 기준 남은 N면 / M면'), 플랜 B에도 붙인다. 확률·퍼센트는 쓰지 않는다. 판단 방법은 docs/route-engine.md.
- **대중교통 한도 초과 (카카오·TMAP 모두)**: 결과 목록 위에 안내 카드. 상세에는 '플랜 B 전환은 새 조회 없이 계산해요'.

## 아직 안 되는 것

- 승차 인원 자료가 없는 역(GTX-A·신분당선)의 주차장 문구는 '주의'로 나온다.
- 귀가 알림과 '자리 없어요'는 위젯 테스트와 Android 에뮬레이터까지 확인했다 (2027-01-02, 내비 앱이 없어 내비를 고르는 창까지). 실기기에서 알림이 제시간에 오는지, 내비가 플랜 B로 다시 열리는지 확인이 필요하다. iOS는 확인하지 않았다.
- 카카오내비는 단위 테스트(가짜 SDK)와 Android 빌드까지만 확인했다. 앱 키·플랫폼 등록 후 실기기에서 목적지가 제대로 잡히는지 확인이 필요하다. iOS는 Info.plist에 `kakaonavi-sdk` 스킴만 넣었고 확인하지 않았다 (스토어 ID `417698849`도 확인 전).
- 티맵 URL Scheme 파라미터는 공식 문서로 확인하지 못했다. 실기기에서 목적지가 제대로 잡히는지 확인이 필요하다.
- iOS 빌드는 Mac이 없어 확인하지 않았다 (Info.plist 권한·스킴만 넣어 둠).

## 완료 기준 확인 방법

1. 서버를 `0.0.0.0:8000`으로 띄우고 폰 브라우저에서 `http://<PC IP>:8000/health`가 열리는지 본다.
2. 앱 첫 실행 → 차량 정보 저장.
3. 출발지 '현재 위치', 도착지 검색, 머무는 시간(또는 귀가 예정 시각)을 넣고 결과 목록을 본다 (비교 기준 2개, 카드마다 플랜 B·귀가 마감).
4. 1순위 카드 → 상세 → 지도에 주차장·역·플랜 B가 보이는지, "운전 안내 시작"으로 티맵·네이버 지도가 그 주차장으로 안내하는지.
5. 실제로 주차장까지 운전하고 대중교통으로 도착지까지 간다.
