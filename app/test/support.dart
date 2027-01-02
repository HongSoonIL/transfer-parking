/// 테스트가 함께 쓰는 가짜 응답과 도우미.
library;

import 'dart:convert';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:transfer_parking/format.dart';
import 'package:transfer_parking/models.dart';
import 'package:transfer_parking/settings.dart';
import 'package:transfer_parking/ui/theme.dart';

/// 기차역·광역버스 정류장·고속버스 터미널·전철역이 모두 나오는 가상의 지도에서 받은 POST /plans 응답
/// (server/tests/test_planner_hubs.py의 가짜 데이터). plan_response.json은 label·kind가 없는 예전 서버의 응답이다.
Map<String, dynamic> hubsPlan() =>
    jsonDecode(File('test/fixtures/plan_hubs_response.json').readAsStringSync()) as Map<String, dynamic>;

Map<String, dynamic> option(Map<String, dynamic> plan, String label) => (plan['options'] as List)
    .cast<Map<String, dynamic>>()
    .firstWhere((o) => (o['station'] as Map)['label'] == label);

/// 비교 기준의 시간·비용을 바꾼다. kind: drive_through | transit_only
void setBaseline(Map<String, dynamic> plan, String kind, {int? min, int? cost, bool complete = true}) {
  final b = (plan['baselines'] as List).cast<Map<String, dynamic>>().firstWhere((b) => b['kind'] == kind);
  final route = b['route'] as Map<String, dynamic>;
  if (min != null) b['total_min'] = min;
  if (cost != null) b['cost'] = (route['cost'] as Map)['total'] = cost;
  b['cost_complete'] = (route['cost'] as Map)['complete'] = complete;
}

/// 계산하지 못한 비교 기준 (서버 baseline_out과 같은 꼴)
void failBaseline(Map<String, dynamic> plan, String kind) {
  final b = (plan['baselines'] as List).cast<Map<String, dynamic>>().firstWhere((b) => b['kind'] == kind);
  b.addAll({'ok': false, 'total_min': null, 'cost': null, 'cost_complete': false, 'route': null});
}

PlanResult parse(Map<String, dynamic> plan) => PlanResult.fromJson(plan);

Future<AppSettings> testSettings() async {
  SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0, 'nav.app': 'tmap'});
  return AppSettings.load();
}

/// 실제 앱(main.dart)처럼 기본 위젯의 글자도 한국어로 나온다
Widget appOf(Widget home) => MaterialApp(
      theme: buildTheme(),
      localizationsDelegates: GlobalMaterialLocalizations.delegates,
      supportedLocales: const [Locale('ko')],
      home: home,
    );

/// 앱의 본문 글꼴로 그리게 한다 (setUpAll에서 부른다). 시험용 글꼴은 글자 폭이 달라 글이 잘리는지 볼 수 없다.
Future<void> loadFonts() async {
  TestWidgetsFlutterBinding.ensureInitialized();
  final font = FontLoader(kPretendard);
  for (final w in ['Regular', 'Medium', 'SemiBold', 'Bold', 'ExtraBold']) {
    font.addFont(rootBundle.load('assets/fonts/Pretendard-$w.otf'));
  }
  await font.load();
}

http.Response jsonResponse(Object body, [int status = 200]) => http.Response.bytes(utf8.encode(jsonEncode(body)), status);

/// 낱말 단위로 줄바꿈하는 문장(keepAll)을 보이는 글자로 찾는다
Finder said(String text) => find.text(keepAll(text));
Finder saidPart(String text) => find.textContaining(keepAll(text));
