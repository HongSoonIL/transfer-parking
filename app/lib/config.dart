/// 빌드 때 --dart-define으로 넣는 값. 외부 API 키는 앱에 넣지 않는다 (경로 계산은 서버가 한다).
///
///   flutter run --dart-define=API_BASE_URL=http://192.168.0.10:8000 \
///               --dart-define=NAVER_MAP_CLIENT_ID=xxxx
///
/// NAVER_MAP_CLIENT_ID는 지도 SDK의 클라이언트 ID(앱 패키지명으로 제한되는 공개 식별자)라 앱에 들어간다.
class AppConfig {
  /// 서버 주소 기본값. 설정 화면에서 바꿀 수 있다. Android 에뮬레이터에서 PC는 10.0.2.2.
  static const defaultApiBaseUrl =
      String.fromEnvironment('API_BASE_URL', defaultValue: 'http://10.0.2.2:8000');

  static const naverMapClientId = String.fromEnvironment('NAVER_MAP_CLIENT_ID');

  static bool get hasNaverMap => naverMapClientId.isNotEmpty;

  /// 네이버 지도 URL Scheme의 appname (앱 식별자)
  static const appId = 'kr.transferparking.transfer_parking';
}
