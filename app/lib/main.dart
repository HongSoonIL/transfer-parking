import 'package:flutter_naver_map/flutter_naver_map.dart';
import 'package:kakao_flutter_sdk_navi/kakao_flutter_sdk_navi.dart';
import 'package:material_ui/material_ui.dart';

import 'config.dart';
import 'screens/search_screen.dart';
import 'screens/settings_screen.dart';
import 'settings.dart';
import 'ui/theme.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  if (AppConfig.hasNaverMap) {
    await FlutterNaverMap().init(
      clientId: AppConfig.naverMapClientId,
      onAuthFailed: (e) => debugPrint('네이버 지도 인증 실패: $e'),
    );
  }
  if (AppConfig.hasKakaoNavi) {
    KakaoSdk.init(nativeAppKey: AppConfig.kakaoNativeAppKey);
  }
  final settings = await AppSettings.load();
  runApp(TransferParkingApp(settings: settings));
}

class TransferParkingApp extends StatelessWidget {
  final AppSettings settings;
  const TransferParkingApp({super.key, required this.settings});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: '대고타',
      debugShowCheckedModeBanner: false,
      // 다크 테마는 아직 디자인 전이라 밝은 화면만 쓴다
      theme: buildTheme(),
      themeMode: ThemeMode.light,
      // 날짜·시각 고르기처럼 기본 위젯이 쓰는 글자도 한국어로 (화면이 한국어뿐이라 기기 언어와 상관없이)
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      supportedLocales: const [Locale('ko')],
      // F2: 첫 실행이면 차량 설정부터
      home: settings.vehicleConfigured
          ? SearchScreen(settings: settings)
          : SettingsScreen(settings: settings, firstRun: true),
    );
  }
}
