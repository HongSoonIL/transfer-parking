import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:transfer_parking/alarm.dart';
import 'package:transfer_parking/api.dart';
import 'package:transfer_parking/config.dart';
import 'package:transfer_parking/format.dart';
import 'package:transfer_parking/main.dart';
import 'package:transfer_parking/models.dart';
import 'package:transfer_parking/navigation.dart';
import 'package:transfer_parking/screens/baseline_screen.dart';
import 'package:transfer_parking/screens/detail_screen.dart';
import 'package:transfer_parking/route_legs.dart';
import 'package:transfer_parking/screens/results_screen.dart';
import 'package:transfer_parking/screens/search_screen.dart';
import 'package:transfer_parking/screens/settings_screen.dart';
import 'package:transfer_parking/settings.dart';
import 'package:transfer_parking/ui/lines.dart';
import 'package:transfer_parking/ui/route_line.dart';
import 'package:transfer_parking/ui/theme.dart';

import 'support.dart' show jsonResponse, said, saidPart;

/// 서버 POST /plans 응답 예시 (server/tests/test_api.py와 같은 조건의 가짜 데이터 결과).
Map<String, dynamic> samplePlan() =>
    jsonDecode(File('test/fixtures/plan_response.json').readAsStringSync()) as Map<String, dynamic>;

/// POST /plans/{id}/replan 응답 예시 (위 계획에서 월롱역 환승이 차 있을 때).
Map<String, dynamic> sampleReplan() =>
    jsonDecode(File('test/fixtures/replan_response.json').readAsStringSync()) as Map<String, dynamic>;

class FakeAlarms implements DeadlineAlarms {
  final List<AlarmPlan> scheduled = [];
  final List<bool> asked = []; // 예약할 때마다 정확한 알람 권한을 물었는지
  bool exact = true; // 정확한 알람 권한이 있는지
  int cancels = 0;
  @override
  Future<AlarmResult> schedule(AlarmPlan plan, {bool askExact = true}) async {
    scheduled.add(plan);
    asked.add(askExact);
    return AlarmResult(true, exact: exact);
  }

  @override
  Future<void> cancel() async => cancels++;
}

class _FakeKakao implements KakaoNaviClient {
  final bool installed;
  final bool fail;
  final List<NavTarget> navigated = [];
  _FakeKakao({required this.installed, this.fail = false});

  @override
  Future<bool> isInstalled() async => installed;

  @override
  Future<void> navigate(NavTarget t) async {
    if (fail) throw StateError('SDK 오류');
    navigated.add(t);
  }
}

const _origin = Place(name: '파평면', lat: 37.9147, lng: 126.8410);
const _dest = Place(name: '명동역', lat: 37.560989, lng: 126.986325, kind: 'station');

void main() {
  test('format', () {
    expect(hm(45), '45분');
    expect(hm(65), '1시간 05분');
    expect(won(12345), '12,345원');
    expect(won(500), '500원');
    expect([30, 60, 210].map(duration), ['30분', '1시간', '3시간 30분']);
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

  test('plan query sends stay time and keeps it when the order changes', () {
    const q = PlanQuery(origin: _origin, dest: _dest, kmPerL: 12, fuel: 'gasoline', stayMin: 210);
    expect(q.toJson()['stay_min'], 210);
    expect(q.toJson().containsKey('return_at'), isFalse);
    expect(q.withOrder('cheap').toJson()['stay_min'], 210);
  });

  testWidgets('stay time can be picked, adjusted and cleared on the search screen', (tester) async {
    SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0});
    final settings = await AppSettings.load();
    await tester.pumpWidget(MaterialApp(theme: buildTheme(), home: SearchScreen(settings: settings)));
    Future<void> open(String value) async {
      await tester.ensureVisible(find.bySemanticsLabel('도착지에서 머무는 시간 (선택) $value'));
      await tester.tap(find.bySemanticsLabel('도착지에서 머무는 시간 (선택) $value'));
      await tester.pumpAndSettle();
    }

    await open('정하지 않음');
    await tester.tap(find.widgetWithText(ChoiceChip, '4시간'));
    await tester.pump();
    await tester.tap(find.byTooltip('30분 늘리기'));
    await tester.pump();
    expect(tester.widget<Text>(find.byKey(const Key('stay-value'))).data, '4시간 30분');
    await tester.tap(find.text('이 시간으로 계산'));
    await tester.pumpAndSettle();
    expect(find.text('4시간 30분'), findsOneWidget);
    await open('4시간 30분'); // 다시 열면 고른 값에서 시작한다
    expect(tester.widget<Text>(find.byKey(const Key('stay-value'))).data, '4시간 30분');
    await tester.tap(find.text('이 시간으로 계산'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('머무는 시간 지우기'));
    await tester.pump();
    expect(find.text('4시간 30분'), findsNothing);
  });

  testWidgets('results show the stay time', (tester) async {
    SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0});
    final settings = await AppSettings.load();
    final j = samplePlan()
      ..['return_at'] = null
      ..['stay_min'] = 210;
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: ResultList(result: PlanResult.fromJson(j), settings: settings))));
    expect(find.textContaining('3시간 30분 머무름'), findsOneWidget);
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

  test('app token header is sent only when set', () async {
    final seen = <String?>[];
    final client = MockClient((r) async {
      seen.add(r.headers['X-App-Token'] ?? r.headers['x-app-token']);
      return http.Response.bytes(utf8.encode(jsonEncode({'detail': '요청이 너무 많아요.'})), 429);
    });
    const q = PlanQuery(origin: _origin, dest: _dest, kmPerL: 12, fuel: 'gasoline');
    final api = ApiClient('http://x', client: client, appToken: 'secret');
    await expectLater(api.places('명동'), throwsA(isA<ApiException>()));
    await expectLater(api.plan(q), throwsA(isA<ApiException>().having((e) => e.message, 'message', '요청이 너무 많아요.')));
    await expectLater(api.replan('id', 1, const ['a']), throwsA(isA<ApiException>()));
    await expectLater(ApiClient('http://x', client: client, appToken: '').places('명동'), throwsA(isA<ApiException>()));
    expect(seen, ['secret', 'secret', 'secret', null]);
  });

  testWidgets('release app hides the server address and ignores a saved one', (tester) async {
    SharedPreferences.setMockInitialValues({'server.base_url': 'http://100.1.2.3:8000', 'vehicle.km_per_l': 12.0});
    final prefs = await SharedPreferences.getInstance();
    for (final editable in [true, false]) {
      final s = AppSettings(prefs, canEditServer: editable);
      expect(s.apiBaseUrl, editable ? 'http://100.1.2.3:8000' : AppConfig.defaultApiBaseUrl);
      await tester.pumpWidget(MaterialApp(key: ValueKey(editable), home: SettingsScreen(settings: s)));
      await tester.scrollUntilVisible(find.text('저장'), 200, scrollable: find.byType(Scrollable).first);
      expect(find.text('서버 주소 (개발용)'), editable ? findsOneWidget : findsNothing);
    }
  });

  test('navigation uris', () {
    const t = NavTarget('월롱역 환승', 37.7983, 126.792);
    expect(navUri('naver', t).toString(), startsWith('nmap://route/car?dlat=37.7983&dlng=126.792&dname='));
    expect(navUri('tmap', t).toString(), contains('rGoX=126.792&rGoY=37.7983'));
    expect(() => navUri('kakao', t), throwsArgumentError); // 카카오내비는 URL Scheme이 아니라 SDK
  });

  group('카카오내비 (F7)', () {
    const t = NavTarget('월롱역 환승', 37.7983, 126.792);

    test('installed → SDK navigate with the target', () async {
      final k = _FakeKakao(installed: true);
      expect(await openNavigation('kakao', t, kakao: k), isTrue);
      expect(k.navigated.single.name, '월롱역 환승');
      expect(k.navigated.single.lat, 37.7983);
    });

    test('not installed or SDK error → false (store), no navigate', () async {
      final k = _FakeKakao(installed: false);
      expect(await openNavigation('kakao', t, kakao: k), isFalse);
      expect(k.navigated, isEmpty);
      expect(await openNavigation('kakao', t, kakao: _FakeKakao(installed: true, fail: true)), isFalse);
    });

    test('hidden without a native app key, and a saved kakao choice falls back to asking', () async {
      expect(availableNavLabels(kakao: false).keys, ['tmap', 'naver']);
      expect(availableNavLabels(kakao: true).keys, ['tmap', 'naver', 'kakao']);
      SharedPreferences.setMockInitialValues({'nav.app': 'kakao'});
      final s = await AppSettings.load();
      expect(AppConfig.hasKakaoNavi, isFalse); // 테스트 빌드에는 키를 넣지 않는다
      expect(s.navApp, isNull);
    });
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
    expect(find.text('자가용으로 끝까지'), findsOneWidget);
    expect(find.text('대중교통만'), findsOneWidget);
    expect(find.textContaining('플랜 B ·'), findsNWidgets(r.options.length));
    // 귀가 마감: 계산된 카드는 시각, 못 한 카드는 그렇다고 쓴다
    final withDeadline = r.options.where((o) => o.deadline?.leaveBy != null).length;
    expect(saidPart('까지 출발하세요'), findsNWidgets(withDeadline));
    expect(find.text('귀가 마감을 계산하지 못했어요'), findsNWidgets(r.options.length - withDeadline));
    // 후보끼리 같은 눈금의 노선도 띠가 카드마다 하나
    expect(find.byType(RouteStrip), findsNWidgets(r.options.length));
    // 주차 상태 문구 3단계: 카드마다 한 줄
    for (final o in r.options) {
      expect(o.parkingStatus, isNotNull);
      expect(['relaxed', 'caution', 'crowded'], contains(o.parkingStatus!.level));
    }
    final texts = r.options.map((o) => o.parkingStatus!.text).toSet();
    for (final t in texts) {
      expect(find.text(t), findsWidgets);
    }
  });

  test('replan response parses', () {
    final rp = ReplanResult.fromJson(sampleReplan());
    expect(rp.found, isTrue);
    expect(rp.current!.kind, 'same_station');
    expect(rp.current!.lot!.name, '월롱 제2');
    expect(rp.current!.navLat, rp.current!.lot!.lat);
    expect(rp.current!.deadline?.leaveBy, isNotNull);
    expect(rp.current!.planB, isNotNull); // 거기도 차 있을 때 갈 곳
    expect(jsonEncode(sampleReplan()), isNot(matches(RegExp(r'확률|퍼센트|\d+\s*%'))));
  });

  group('F8 자리 없어요', () {
    late AppSettings settings;
    late PlanResult r;
    late PlanOption wollong;
    late List<NavTarget> navigated;
    late FakeAlarms alarms;

    setUp(() async {
      SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0, 'nav.app': 'tmap'});
      settings = await AppSettings.load();
      r = PlanResult.fromJson(samplePlan());
      wollong = r.options.firstWhere((o) => o.station.name == '월롱');
      navigated = [];
      alarms = FakeAlarms();
    });

    Widget detail(MockClient client, {bool opens = true}) => MaterialApp(
          home: DetailScreen(
            option: wollong,
            result: r,
            settings: settings,
            api: ApiClient('http://x', client: client),
            navigate: (app, t) async {
              navigated.add(t);
              return opens;
            },
            alarms: alarms,
            clock: () => DateTime(2026, 11, 20, 8, 0),
          ),
        );

    testWidgets('replan switches to plan B and calls navigation again', (tester) async {
      Map<String, dynamic>? sent;
      final client = MockClient((req) async {
        expect(req.url.path, '/plans/sample-plan/replan');
        sent = jsonDecode(req.body) as Map<String, dynamic>;
        return http.Response.bytes(utf8.encode(jsonEncode(sampleReplan())), 200);
      });
      await tester.pumpWidget(detail(client));
      await tester.tap(find.byKey(const Key('no-space')));
      await tester.pumpAndSettle();
      expect(sent!['rank'], wollong.rank);
      expect(sent!['full_lot_ids'], [wollong.lot.lotId]);
      expect(navigated.single.name, '월롱 제2');
      expect(saidPart('플랜 B로\n바꿨어요'), findsOneWidget);
      expect(find.textContaining('내비를 다시 열었어요', findRichText: true), findsOneWidget);
      expect(find.text('지금 가는 주차장'), findsOneWidget);
      expect(tester.widget<Text>(find.byKey(const Key('full-lots'))).data, wollong.lot.name);
      expect(find.text('여기도 자리 없어요 → 다음 플랜 B'), findsOneWidget);
      // F9: 바꾼 곳의 귀가 마감 30분 전으로 알림을 맞춘다
      final leave = ReplanResult.fromJson(sampleReplan()).current!.deadline!.leaveBy!;
      expect(alarms.scheduled.last.at, leave.subtract(const Duration(minutes: 30)));
    });

    testWidgets('내비가 없어 스토어로 갔으면 내비를 열었다고 하지 않는다', (tester) async {
      await tester.pumpWidget(detail(MockClient((_) async => jsonResponse(sampleReplan())), opens: false));
      await tester.tap(find.byKey(const Key('no-space')));
      await tester.pumpAndSettle();
      expect(navigated, hasLength(1));
      expect(saidPart('플랜 B로\n바꿨어요'), findsOneWidget);
      expect(find.textContaining('내비를 다시 열었어요', findRichText: true), findsNothing);
    });

    testWidgets('24시간 주차장으로 바꾸면 마감을 계산하지 못했다고 하지 않는다', (tester) async {
      final body = sampleReplan();
      final d = (body['current'] as Map)['deadline'] as Map<String, dynamic>;
      d.addAll({
        'leave_by': null,
        'last_train': null,
        'lot_close': null,
        'limited_by': 'open',
        'basis': null,
        'notes': ['24시간 주차장이라 귀가 마감이 없어요'],
      });
      await tester.pumpWidget(detail(MockClient((_) async => jsonResponse(body))));
      await tester.tap(find.byKey(const Key('no-space')));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(find.byKey(const Key('alarm-switch')), 200,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      expect(find.text('언제 출발해도\n차를 찾을 수 있어요'), findsOneWidget);
      expect(saidPart('24시간 주차장이라 귀가 마감이 없어요'), findsOneWidget);
      expect(saidPart('마감이 없어 알림도 필요 없어요'), findsOneWidget);
      expect(find.textContaining('계산하지 못'), findsNothing);
    });

    testWidgets('도착하기 전에 지나는 마감으로는 알림을 맞추지 않는다', (tester) async {
      final plan = samplePlan();
      final w = (plan['options'] as List).cast<Map<String, dynamic>>().firstWhere((o) => (o['station'] as Map)['name'] == '월롱');
      (w['deadline'] as Map)['leave_by'] = '2026-11-20T09:30'; // 09:36에 도착한다
      r = PlanResult.fromJson(plan);
      wollong = r.options.firstWhere((o) => o.station.name == '월롱');
      await tester.pumpWidget(detail(MockClient((_) async => http.Response('{}', 500))));
      expect(saidPart('도착하기 전에 귀가 마감(09:30)이 지나요'), findsOneWidget); // 아래 고정 영역
      await tester.tap(find.textContaining('운전 안내 시작'));
      await tester.pumpAndSettle();
      expect(navigated, hasLength(1)); // 운전 안내는 그대로 된다
      expect(alarms.scheduled, isEmpty);
      await tester.scrollUntilVisible(find.byKey(const Key('alarm-switch')), 200,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      expect(find.text('도착하기 전에\n마감(09:30)이 지나요'), findsOneWidget);
      expect(find.textContaining('까지 출발하면'), findsNothing);
      expect(said('도착하기 전에 마감이 지나 맞출 수 없어요'), findsOneWidget);
      expect(tester.widget<Switch>(find.byKey(const Key('alarm-switch'))).onChanged, isNull);
    });

    testWidgets('플랜 B로 바꾸면 추가 시간만큼 늦게 도착한다고 보고 마감을 견준다', (tester) async {
      final body = sampleReplan();
      // 처음 계획은 09:36 도착, 바꾼 곳은 6분 더 걸려 09:42 도착
      ((body['current'] as Map)['deadline'] as Map)['leave_by'] = '2026-11-20T09:40';
      await tester.pumpWidget(detail(MockClient((_) async => jsonResponse(body))));
      await tester.tap(find.byKey(const Key('no-space')));
      await tester.pumpAndSettle();
      expect(alarms.scheduled, isEmpty);
      await tester.scrollUntilVisible(find.byKey(const Key('alarm-switch')), 200,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      expect(find.text('도착하기 전에\n마감(09:40)이 지나요'), findsOneWidget);
    });

    testWidgets('F9 starting navigation sets the return alarm, switch turns it off', (tester) async {
      final client = MockClient((_) async => http.Response('{}', 500));
      await tester.pumpWidget(detail(client));
      await tester.tap(find.textContaining('운전 안내 시작'));
      await tester.pumpAndSettle();
      final leave = wollong.deadline!.leaveBy!;
      expect(alarms.scheduled.single.at, leave.subtract(const Duration(minutes: 30)));
      expect(alarms.scheduled.single.body, contains(wollong.lot.name));
      expect(navigated.single.name, wollong.lot.name);
      await tester.scrollUntilVisible(find.byKey(const Key('alarm-switch')), 300,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      await tester.ensureVisible(find.byKey(const Key('alarm-switch')));
      await tester.pumpAndSettle();
      expect(saidPart('${hhmm(leave.subtract(const Duration(minutes: 30)))}에 알려요'), findsOneWidget);
      await tester.tap(find.byKey(const Key('alarm-switch')));
      await tester.pumpAndSettle();
      expect(alarms.cancels, 1);
      expect(said('꺼져 있어요'), findsOneWidget);
    });

    testWidgets('정확한 알람 권한이 없으면 얼마나 늦을 수 있는지 사실대로 알려준다', (tester) async {
      alarms.exact = false;
      await tester.pumpWidget(detail(MockClient((_) async => http.Response('{}', 500))));
      await tester.tap(find.textContaining('운전 안내 시작'));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(find.byKey(const Key('alarm-switch')), 300,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      expect(saidPart('최대 1시간 늦게 올 수 있어요'), findsOneWidget);
    });

    testWidgets('정확한 알람 권한은 처음 한 번과 알림을 직접 켤 때만 묻는다', (tester) async {
      alarms.exact = false; // 물어봤지만 허용하지 않았다
      final client = MockClient((_) async => jsonResponse(sampleReplan()));
      await tester.pumpWidget(detail(client));
      await tester.tap(find.textContaining('운전 안내 시작'));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('no-space')));
      await tester.pumpAndSettle();
      expect(alarms.asked, [true, false]); // 자리가 없어 급할 때 설정 화면을 또 띄우지 않는다
      await tester.scrollUntilVisible(find.byKey(const Key('alarm-switch')), 300,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      await tester.ensureVisible(find.byKey(const Key('alarm-switch')));
      await tester.pumpAndSettle();
      for (var i = 0; i < 2; i++) {
        await tester.tap(find.byKey(const Key('alarm-switch'))); // 끄고, 다시 켠다
        await tester.pumpAndSettle();
      }
      expect(alarms.asked, [true, false, true]);
    });

    testWidgets('직접 끈 귀가 알림은 운전 안내를 다시 시작해도 꺼져 있다', (tester) async {
      await tester.pumpWidget(detail(MockClient((_) async => http.Response('{}', 500))));
      await tester.tap(find.textContaining('운전 안내 시작'));
      await tester.pumpAndSettle();
      await tester.scrollUntilVisible(find.byKey(const Key('alarm-switch')), 300,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      await tester.ensureVisible(find.byKey(const Key('alarm-switch')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const Key('alarm-switch')));
      await tester.pumpAndSettle();
      await tester.tap(find.textContaining('운전 안내 시작'));
      await tester.pumpAndSettle();
      expect(alarms.scheduled, hasLength(1));
      expect(navigated, hasLength(2));
    });

    testWidgets('falls back to the first plan B when the server lost the plan', (tester) async {
      final client = MockClient((_) async =>
          http.Response.bytes(utf8.encode(jsonEncode({'detail': '저장된 계획이 없어요'})), 404));
      await tester.pumpWidget(detail(client));
      await tester.tap(find.byKey(const Key('no-space')));
      await tester.pumpAndSettle();
      expect(navigated.single.name, wollong.planB!.lot!.name);
      expect(find.textContaining('처음 받은 플랜 B'), findsOneWidget);
    });
  });

  test('F9 deadline alarm time and wording', () {
    final leave = DateTime(2026, 11, 20, 21, 45);
    final a = deadlineAlarm(
        leaveBy: leave, leadMin: 30, now: DateTime(2026, 11, 20, 8), carAt: '월롱역 환승', destLabel: '명동역', basis: '막차 기준')!;
    expect(a.at, DateTime(2026, 11, 20, 21, 15));
    expect(a.title, '귀가 마감 21:45 · 30분 남았어요');
    expect(a.body, '월롱역 환승에 둔 차를 찾으려면 21:45까지 명동역에서 출발하세요 (막차 기준)');
    expect('${a.title} ${a.body}', isNot(matches(RegExp(r'확률|퍼센트|\d+\s*%'))));
    // 알림 시각이 지났으면 맞추지 않는다
    expect(deadlineAlarm(leaveBy: leave, leadMin: 30, now: DateTime(2026, 11, 20, 21, 20), carAt: '', destLabel: ''), isNull);
    expect(alarmSkipReason(leave, 30, DateTime(2026, 11, 20, 21, 20)), contains('30분이 안 남아'));
    expect(alarmSkipReason(null, 30, DateTime(2026, 11, 20, 8)), contains('계산하지 못해'));
    // 마감이 도착하기도 전에 지나면 (저녁 출발) 알릴 것이 없다
    final late = leave.add(const Duration(minutes: 5));
    expect(
        deadlineAlarm(
            leaveBy: leave, leadMin: 30, now: DateTime(2026, 11, 20, 8), arriveAt: late, carAt: '', destLabel: ''),
        isNull);
    expect(alarmSkipReason(leave, 30, DateTime(2026, 11, 20, 8), arriveAt: late), contains('도착하기 전에'));
  });

  test('route legs for the line strip and rail', () {
    final r = PlanResult.fromJson(samplePlan());
    final wollong = r.options.firstWhere((o) => o.station.name == '월롱');
    final legs = routeLegs(wollong);
    expect(legs.driveMin, 25);
    expect(legs.parkMin, 7);
    expect(legs.rides.map((l) => l.name), ['경의중앙선', 'GTX-A', '버스 900']);
    expect(legs.rides.first.walkBefore, 13);
    expect(legs.rides[1].walkBefore, 4);
    expect(legs.walkAfter, 2);
    expect(routeLines(legs).map((l) => l.name), ['경의중앙선', 'GTX-A', '버스']);
    expect(stopName(legs.rides.first, '월롱'), '월롱역');
    expect(stopName(legs.rides.last, '가짜정류장A'), '가짜정류장A');
  });

  test('bus colors follow Seoul and Gyeonggi bus types', () {
    final r = PlanResult.fromJson(samplePlan());
    final wollong = r.options.firstWhere((o) => o.station.name == '월롱');
    final bus = routeLegs(wollong).rides.last;
    expect(bus.busType, 'seoul_trunk');
    expect(routeLines(routeLegs(wollong)).last.busType, 'seoul_trunk'); // 머리 배지 '버스'도 첫 버스 색
    expect(lineColor('bus', '버스 501', 'seoul_trunk'), const Color(0xFF3D5BAB)); // 서울 간선 파랑
    expect(lineColor('bus', '버스 동작01', 'seoul_village'), isNot(lineColor('bus', '버스 5511', 'seoul_branch')));
    expect(lineColor('bus', '버스 075', 'gyeonggi_village'), isNot(lineColor('bus', '버스 동작01', 'seoul_village')));
    expect(lineColor('bus', '버스 1200', 'express'), const Color(0xFFE60012)); // 직행좌석·광역 빨강
    expect(lineColor('bus', '버스 900'), busColor); // 종류를 모르면 기본 파랑
    expect(lineColor('subway', 'GTX-A', 'express'), lineColor('subway', 'GTX-A')); // 지하철은 상관없음
  });

  group('F4 비교 기준 상세', () {
    late AppSettings settings;
    late PlanResult r;

    setUp(() async {
      SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0});
      settings = await AppSettings.load();
      r = PlanResult.fromJson(samplePlan());
    });

    test('baseline routes parse', () {
      final drive = r.baselines.firstWhere((b) => b.kind == 'drive_through').route!;
      expect(drive.lot!.name, '남산동 공영주차장');
      expect(drive.planB!.lot!.name, '회현동 공영주차장');
      expect(baselineLegs(drive).driveMin, 76);
      expect(baselineLegs(drive).rides, isEmpty);
      final transit = r.baselines.firstWhere((b) => b.kind == 'transit_only').route!;
      final legs = baselineLegs(transit);
      expect(legs.driveMin, 0);
      expect(legs.rides.map((l) => l.name), ['버스 90', '경의중앙선', 'GTX-A', '4호선']);
      expect(legs.rides.first.busType, 'city');
    });

    testWidgets('tapping 대중교통만 opens its route', (tester) async {
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: ResultList(result: r, settings: settings))));
      await tester.tap(find.text('대중교통만'));
      await tester.pumpAndSettle();
      expect(find.byType(BaselineScreen), findsOneWidget);
      expect(find.byType(RouteRail), findsOneWidget);
      expect(find.text('파평면사무소'), findsOneWidget); // 첫 버스 타는 곳
      expect(find.text('대곡역'), findsOneWidget);
      expect(find.text('명동역 도착'), findsOneWidget);
      expect(find.text('도착지 주차장'), findsNothing); // 주차하지 않는다
    });

    testWidgets('tapping 자가용으로 끝까지 shows the destination lot and its plan B', (tester) async {
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: ResultList(result: r, settings: settings))));
      await tester.tap(find.text('자가용으로 끝까지'));
      await tester.pumpAndSettle();
      expect(find.byType(BaselineScreen), findsOneWidget);
      expect(find.text('남산동 공영주차장'), findsWidgets); // 노선도 P 줄과 주차장 칸
      expect(find.textContaining(keepAll('도착지까지 280m')), findsOneWidget);
      await tester.scrollUntilVisible(find.text('자가용으로 끝까지 · 회현동 공영주차장'), 300,
          scrollable: find.descendant(of: find.byType(ListView), matching: find.byType(Scrollable)));
      expect(find.text('플랜 B · 자리 없으면'), findsOneWidget);
    });

    testWidgets('a baseline without a route is not tappable', (tester) async {
      final j = samplePlan();
      ((j['baselines'] as List)[1] as Map<String, dynamic>)['route'] = null;
      await tester.pumpWidget(
          MaterialApp(home: Scaffold(body: ResultList(result: PlanResult.fromJson(j), settings: settings))));
      await tester.tap(find.text('대중교통만'));
      await tester.pumpAndSettle();
      expect(find.byType(BaselineScreen), findsNothing);
    });
  });

  test('compare to driving reads as one Korean sentence', () {
    final r = PlanResult.fromJson(samplePlan());
    final drive = r.baselines.first;
    final wollong = r.options.firstWhere((o) => o.station.name == '월롱');
    expect(compareToDrive(wollong, drive), '자가용보다 13분 느리고 54,096원 저렴해요');
  });

  testWidgets('screens fit a small phone with large text', (tester) async {
    SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0, 'nav.app': 'tmap'});
    final settings = await AppSettings.load();
    final r = PlanResult.fromJson(samplePlan());
    addTearDown(tester.view.reset);
    Widget wrap(Widget child) => MaterialApp(
          theme: buildTheme(),
          home: MediaQuery.withClampedTextScaling(minScaleFactor: 1.3, maxScaleFactor: 1.3, child: child),
        );
    Future<void> fits(String name, Widget screen) async {
      await tester.pumpWidget(wrap(screen));
      await tester.pump();
      expect(tester.takeException(), isNull, reason: name);
    }

    // 320px 폭, 그리고 목록 끝까지 한 번에 그려지도록 아주 긴 화면
    for (final height in [640.0, 4000.0]) {
      tester.view.physicalSize = Size(320, height);
      tester.view.devicePixelRatio = 1;
      await fits('results', Scaffold(body: ResultList(result: r, settings: settings)));
      await fits('search', SearchScreen(settings: settings));
      await fits('stay', const Scaffold(body: StaySheet(initial: 210)));
      for (final o in r.options) {
        await fits(
          'detail ${o.station.name}',
          DetailScreen(option: o, result: r, settings: settings, alarms: FakeAlarms(), navigate: (_, _) async => true),
        );
      }
      for (final b in r.baselines) {
        await fits('baseline ${b.kind}', BaselineScreen(baseline: b, route: b.route!, result: r));
      }
    }
  });

  testWidgets('quota notice is shown on results', (tester) async {
    SharedPreferences.setMockInitialValues({'vehicle.km_per_l': 12.0});
    final settings = await AppSettings.load();
    final j = samplePlan()
      ..['quota_exceeded'] = true
      ..['notices'] = ['오늘 TMAP 대중교통 조회 한도를 다 썼어요. 내일 다시 검색해 주세요.'];
    await tester.pumpWidget(MaterialApp(home: Scaffold(body: ResultList(result: PlanResult.fromJson(j), settings: settings))));
    expect(find.textContaining(keepAll('조회 한도를 다 썼어요')), findsOneWidget);
  });
}
