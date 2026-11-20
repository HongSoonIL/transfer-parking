import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'config.dart';

const fuelLabels = {'gasoline': '휘발유', 'diesel': '경유', 'lpg': 'LPG'};
const navLabels = {'tmap': '티맵', 'naver': '네이버 지도'};

/// 기기에 저장하는 설정 (F2 차량 설정, 서버 주소, 자주 쓰는 내비, F9 귀가 알림). 로그인 없이 기기에만 둔다.
class AppSettings extends ChangeNotifier {
  static const _kKmpl = 'vehicle.km_per_l';
  static const _kFuel = 'vehicle.fuel';
  static const _kApi = 'server.base_url';
  static const _kNav = 'nav.app';
  static const _kAlarmLead = 'alarm.lead_min';
  static const _kAlarmAuto = 'alarm.auto';

  final SharedPreferences _prefs;
  AppSettings(this._prefs);

  static Future<AppSettings> load() async => AppSettings(await SharedPreferences.getInstance());

  /// 첫 실행이면 false → 차량 설정 화면부터 보여준다.
  bool get vehicleConfigured => _prefs.containsKey(_kKmpl);
  double get kmPerL => _prefs.getDouble(_kKmpl) ?? 12.0;
  String get fuel => _prefs.getString(_kFuel) ?? 'gasoline';
  String get apiBaseUrl => _prefs.getString(_kApi) ?? AppConfig.defaultApiBaseUrl;
  String? get navApp => _prefs.getString(_kNav);

  /// F9: 귀가 마감 몇 분 전에 알릴지 (PRD 기본 30분)
  int get alarmLeadMin => _prefs.getInt(_kAlarmLead) ?? 30;

  /// 운전 안내를 시작하면 귀가 알림을 자동으로 맞출지
  bool get alarmAuto => _prefs.getBool(_kAlarmAuto) ?? true;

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
