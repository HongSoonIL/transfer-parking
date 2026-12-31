import 'package:flutter/foundation.dart';

/// 빌드 때 --dart-define으로 넣는 값. 외부 API 키는 앱에 넣지 않는다 (경로 계산은 서버가 한다).
///
///   flutter run --dart-define=API_BASE_URL=http://192.168.0.10:8000 \
///               --dart-define=NAVER_MAP_CLIENT_ID=xxxx \
///               --dart-define=KAKAO_NATIVE_APP_KEY=xxxx
///
/// NAVER_MAP_CLIENT_ID는 지도 SDK의 클라이언트 ID(앱 패키지명으로 제한되는 공개 식별자)라 앱에 들어간다.
/// KAKAO_NATIVE_APP_KEY도 같은 종류의 공개 식별자(카카오 네이티브 앱 키, 패키지명·키 해시로 제한)다. REST API 키는 서버에만 둔다.
class AppConfig {
  /// 서버 주소. 배포용(release) 앱은 이 값만 쓰고, 개발용 앱은 설정 화면에서 바꿀 수 있다. Android 에뮬레이터에서 PC는 10.0.2.2.
  static const defaultApiBaseUrl =
      String.fromEnvironment('API_BASE_URL', defaultValue: 'http://10.0.2.2:8000');

  /// 설정 화면에서 서버 주소를 바꿀 수 있는 빌드인지 (개발용만)
  static const canEditServer = !kReleaseMode;

  /// 서버가 앱을 확인하는 값 (서버 .env의 APP_TOKEN과 같게). 앱에서 꺼내 볼 수 있어 비밀로 믿지 않는다. 없으면 보내지 않는다.
  static const appToken = String.fromEnvironment('APP_TOKEN');

  static const naverMapClientId = String.fromEnvironment('NAVER_MAP_CLIENT_ID');

  static bool get hasNaverMap => naverMapClientId.isNotEmpty;

  /// 카카오내비 SDK(F7). 키가 없으면 카카오내비는 선택지에서 빠진다.
  static const kakaoNativeAppKey = String.fromEnvironment('KAKAO_NATIVE_APP_KEY');

  static bool get hasKakaoNavi => kakaoNativeAppKey.isNotEmpty;

  /// 네이버 지도 URL Scheme의 appname (앱 식별자)
  static const appId = 'kr.transferparking.transfer_parking';
}
