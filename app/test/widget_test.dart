import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:transfer_parking/api.dart';
import 'package:transfer_parking/format.dart';
import 'package:transfer_parking/main.dart';
import 'package:transfer_parking/models.dart';
import 'package:transfer_parking/navigation.dart';
import 'package:transfer_parking/screens/results_screen.dart';
import 'package:transfer_parking/settings.dart';

/// 서버 POST /plans 응답 예시 (server/tests/test_api.py와 같은 조건의 가짜 데이터 결과).
Map<String, dynamic> samplePlan() =>
    jsonDecode(File('test/fixtures/plan_response.json').readAsStringSync()) as Map<String, dynamic>;

const _origin = Place(name: '파평면', lat: 37.9147, lng: 126.8410);
const _dest = Place(name: '명동역', lat: 37.560989, lng: 126.986325, kind: 'station');

void main() {
  test('format', () {
    expect(hm(45), '45분');
    expect(hm(65), '1시간 05분');
    expect(won(12345), '12,345원');
    expect(won(500), '500원');
    expect(hhmm(DateTime(2026, 1, 1, 7, 5)), '07:05');
  });

  test('plan response parses', () {
    final r = PlanResult.fromJson(samplePlan());
    expect(r.options, isNotEmpty);
    expect(r.baselines.map((b) => b.kind), ['drive_through', 'transit_only']);
    for (final o in r.options) {
      expect(o.planB, isNotNull);
      expect(o.timeline.map((l) => l.kind), ['drive', 'park_walk', 'transit']);
    }
  });

  test('plan query json uses local time without timezone', () {
    final q = PlanQuery(
        origin: _origin, dest: _dest, kmPerL: 12, fuel: 'gasoline',
        departAt: DateTime(2026, 11, 20, 8), returnAt: DateTime(2026, 11, 20, 18), order: 'cheap');
    final j = q.toJson();
    expect(j['depart_at'], '2026-11-20T08:00');
    expect(j['return_at'], '2026-11-20T18:00');
    expect((j['origin'] as Map)['label'], '파평면');
    expect(PlanQuery(origin: _origin, dest: _dest, kmPerL: 12, fuel: 'diesel').toJson().containsKey('depart_at'), isFalse);
  });

  test('api error detail is shown', () async {
    final client = MockClient((_) async => http.Response.bytes(
        utf8.encode(jsonEncode({'detail': '귀가 예정 시각이 출발 시각보다 뒤여야 해요.'})), 400));
    final api = ApiClient('http://x/', client: client);
    expect(
      () => api.plan(const PlanQuery(origin: _origin, dest: _dest, kmPerL: 12, fuel: 'gasoline')),
      throwsA(isA<ApiException>().having((e) => e.message, 'message', contains('귀가 예정'))),
    );
  });

  test('navigation uris', () {
    const t = NavTarget('월롱역 환승', 37.7983, 126.792);
    expect(navUri('naver', t).toString(), startsWith('nmap://route/car?dlat=37.7983&dlng=126.792&dname='));
    expect(navUri('tmap', t).toString(), contains('rGoX=126.792&rGoY=37.7983'));
  });

  test('no probability wording in sample cards', () {
    final r = PlanResult.fromJson(samplePlan());
    final drive = r.baselines.first;
    for (final o in r.options) {
      expect(compareToDrive(o, drive) ?? '', isNot(matches(RegExp(r'확률|퍼센트|\d+\s*%'))));
    }
  });

  testWidgets('first run shows vehicle settings', (tester) async {
    SharedPreferences.setMockInitialValues({});
    final settings = await AppSettings.load();
    await tester.pumpWidget(TransferParkingApp(settings: settings));
    expect(find.text('차량 정보'), findsOneWidget);
    await tester.tap(find.text('시작하기'));
    await tester.pumpAndSettle();
    expect(find.text('환승 경로 찾기'), findsOneWidget);
    expect(settings.vehicleConfigured, isTrue);
  });

  testWidgets('results list shows baselines, plan B and deadline on every card', (tester) async {
    SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0});
    final settings = await AppSettings.load();
    final r = PlanResult.fromJson(samplePlan());
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: ResultList(result: r, settings: settings)),
    ));
    expect(find.textContaining('자가용으로 끝까지 ·'), findsOneWidget);
    expect(find.textContaining('대중교통만 ·'), findsOneWidget);
    expect(find.textContaining('플랜 B:'), findsNWidgets(r.options.length));
    expect(find.textContaining('귀가:'), findsNWidgets(r.options.length));
  });
}
