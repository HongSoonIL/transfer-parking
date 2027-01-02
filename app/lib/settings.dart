import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'config.dart';

const fuelLabels = {'gasoline': '휘발유', 'diesel': '경유', 'lpg': 'LPG'};
const navLabels = {'tmap': '티맵', 'naver': '네이버 지도', 'kakao': '카카오내비'};

/// 이 빌드에서 쓸 수 있는 내비. 카카오내비는 네이티브 앱 키가 있어야 한다 (kakao로 테스트에서 바꿀 수 있다).
Map<String, String> availableNavLabels({bool? kakao}) => {
      for (final e in navLabels.entries)
        if (e.key != 'kakao' || (kakao ?? AppConfig.hasKakaoNavi)) e.key: e.value,
    };

/// 기기에 저장하는 설정 (F2 차량 설정, 서버 주소, 자주 쓰는 내비, F9 귀가 알림). 로그인 없이 기기에만 둔다.
class AppSettings extends ChangeNotifier {
  static const _kKmpl = 'vehicle.km_per_l';
  static const _kFuel = 'vehicle.fuel';
  static const _kApi = 'server.base_url';
  static const _kNav = 'nav.app';
  static const _kAlarmLead = 'alarm.lead_min';
  static const _kAlarmAuto = 'alarm.auto';
  static const _kExactDeclined = 'alarm.exact_declined';

  final SharedPreferences _prefs;

  /// 서버 주소를 바꿀 수 있는지. 배포용 앱은 false라 예전에 저장한 주소도 쓰지 않는다.
  final bool canEditServer;
  AppSettings(this._prefs, {this.canEditServer = AppConfig.canEditServer});

  static Future<AppSettings> load() async => AppSettings(await SharedPreferences.getInstance());

  /// 첫 실행이면 false → 차량 설정 화면부터 보여준다.
  bool get vehicleConfigured => _prefs.containsKey(_kKmpl);
  double get kmPerL => _prefs.getDouble(_kKmpl) ?? 12.0;
  String get fuel => _prefs.getString(_kFuel) ?? 'gasoline';
  String get apiBaseUrl => (canEditServer ? _prefs.getString(_kApi) : null) ?? AppConfig.defaultApiBaseUrl;
  /// 저장한 내비. 이 빌드에서 쓸 수 없는 것(키 없이 저장된 카카오내비 등)이면 null → 다시 묻는다.
  String? get navApp {
    final v = _prefs.getString(_kNav);
    return v != null && availableNavLabels().containsKey(v) ? v : null;
  }

  /// F9: 귀가 마감 몇 분 전에 알릴지 (PRD 기본 30분)
  int get alarmLeadMin => _prefs.getInt(_kAlarmLead) ?? 30;

  /// 운전 안내를 시작하면 귀가 알림을 자동으로 맞출지
  bool get alarmAuto => _prefs.getBool(_kAlarmAuto) ?? true;

  /// 정확한 알람 권한을 물었는데 허용하지 않았는지. 운전 안내를 시작할 때마다 설정 화면을 다시 띄우지 않으려고 기억한다.
  bool get exactAlarmDeclined => _prefs.getBool(_kExactDeclined) ?? false;
  Future<void> rememberExactAlarmDeclined() => _prefs.setBool(_kExactDeclined, true);

  Future<void> saveAlarm({int? leadMin, bool? auto}) async {
    if (leadMin != null) await _prefs.setInt(_kAlarmLead, leadMin);
    if (auto != null) await _prefs.setBool(_kAlarmAuto, auto);
    notifyListeners();
  }

  Future<void> saveVehicle({required double kmPerL, required String fuel}) async {
    await _prefs.setDouble(_kKmpl, kmPerL);
    await _prefs.setString(_kFuel, fuel);
    notifyListeners();
  }

  Future<void> saveApiBaseUrl(String url) async {
    final v = url.trim();
    if (v.isEmpty || v == AppConfig.defaultApiBaseUrl) {
      await _prefs.remove(_kApi);
    } else {
      await _prefs.setString(_kApi, v);
    }
    notifyListeners();
  }

  Future<void> saveNavApp(String? app) async {
    if (app == null) {
      await _prefs.remove(_kNav);
    } else {
      await _prefs.setString(_kNav, app);
    }
    notifyListeners();
  }
}
