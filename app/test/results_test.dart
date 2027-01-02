import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:transfer_parking/alarm.dart';
import 'package:transfer_parking/api.dart';
import 'package:transfer_parking/models.dart';
import 'package:transfer_parking/route_legs.dart';
import 'package:transfer_parking/screens/baseline_screen.dart';
import 'package:transfer_parking/screens/detail_screen.dart';
import 'package:transfer_parking/screens/results_screen.dart';
import 'package:transfer_parking/settings.dart';
import 'package:transfer_parking/ui/lines.dart';
import 'package:transfer_parking/ui/route_line.dart';
import 'package:transfer_parking/widgets/baseline_card.dart';

import 'support.dart';

const _query = PlanQuery(
  origin: Place(name: '집', lat: 37.0, lng: 127.0),
  dest: Place(name: '회사', lat: 37.54, lng: 127.0),
  kmPerL: 12,
  fuel: 'gasoline',
  stayMin: 480,
);

class _NoAlarms implements DeadlineAlarms {
  @override
  Future<AlarmResult> schedule(AlarmPlan plan, {bool askExact = true}) async => const AlarmResult(true);
  @override
  Future<void> cancel() async {}
}

void main() {
  late AppSettings settings;
  setUp(() async => settings = await testSettings());

  /// 목록 끝까지 한 번에 그려지는 긴 화면
  void tall(WidgetTester tester, [double width = 400]) {
    tester.view.physicalSize = Size(width, 5000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
  }

  Widget list(Map<String, dynamic> plan, {VoidCallback? onRetry}) =>
      appOf(Scaffold(body: ResultList(result: parse(plan), settings: settings, onRetry: onRetry)));

  Widget detail(PlanResult r, String label) => appOf(DetailScreen(
        option: r.options.firstWhere((o) => o.station.label == label),
        result: r,
        settings: settings,
        alarms: _NoAlarms(),
        navigate: (_, _) async => true,
      ));

  /// 카드 안에서 찾기
  Finder inCard(String title, Finder what) =>
      find.descendant(of: find.ancestor(of: find.text(title), matching: find.byType(InkWell)).first, matching: what);

  group('전철역 말고도 갈아탈 수 있다', () {
    test('탈것을 한 낱말로 부른다', () {
      RideLeg ride(String kind, String name, [String bus = '']) =>
          RideLeg(kind: kind, name: name, start: '', end: '', minutes: 1, busType: bus);
      expect(rideKind(ride('train', 'KTX-산천 606')), 'KTX-산천');
      expect(rideKind(ride('train', 'ITX-청춘 2008')), 'ITX-청춘');
      expect(rideKind(ride('train', '무궁화호 1310')), '무궁화호');
      expect(rideKind(ride('bus', '버스 M5107', 'express')), 'M버스');
      expect(rideKind(ride('bus', '버스 5001·M5107', 'express')), '광역버스');
      expect(rideKind(ride('bus', '시외버스', 'intercity')), '시외버스');
      expect(rideKind(ride('bus', '고속버스', 'intercity')), '고속버스');
      expect(rideKind(ride('bus', '버스 90', 'city')), '버스');
      expect(rideKind(ride('subway', '경의중앙선')), '경의중앙선');
    });

    testWidgets('기차역·버스 정류장·터미널·전철역이 저마다의 이름과 배지로 나온다', (tester) async {
      tall(tester);
      await tester.pumpWidget(list(hubsPlan()));
      for (final (title, badge, spot) in [
        ('가나역 경유', 'KTX', '역까지 도보 2분'),
        ('가나사거리 정류장 경유', 'M버스', '정류장까지 도보 3분'),
        ('가종합버스터미널 경유', '고속버스', '터미널까지 도보 4분'),
        ('전철역 경유', '1호선', '역까지 도보 2분'),
      ]) {
        expect(find.text(title), findsOneWidget);
        expect(inCard(title, find.byWidgetPredicate((w) => w is LineBadge && w.name == badge)), findsOneWidget, reason: title);
        expect(inCard(title, saidPart('주차장에서 $spot')), findsOneWidget, reason: title);
      }
      // 돌아오는 버스 막차는 알 수 없다: 카드에서 바로 알려준다
      expect(inCard('가나사거리 정류장 경유', saidPart('돌아오는 막차를 꼭 확인하세요')), findsOneWidget);
    });

    testWidgets('기차는 떠나고 닿는 시각을, 중간에 갈아타는 대기도 보여준다', (tester) async {
      tall(tester);
      await tester.pumpWidget(detail(parse(hubsPlan()), '가나역'));
      expect(find.text('가나역 경유'), findsOneWidget);
      expect(said('기차 대기 10분 · 08:25 출발 · 30분 · 서울역 08:55 도착'), findsOneWidget);
      expect(said('환승 도보 7분 · 열차 대기 5분 · 10분 · 도착역까지'), findsOneWidget);
      // 세로 노선도의 시각: 출발 · 주차 · 가나역 · 서울역 · 도착
      for (final t in ['08:00', '08:10', '08:15', '08:55', '09:21']) {
        expect(find.descendant(of: find.byType(RouteRail), matching: find.text(t)), findsOneWidget, reason: t);
      }
      expect(saidPart('기차는 좌석이 있는지 먼저 확인하고 예매하세요'), findsOneWidget);
    });

    testWidgets('버스 정류장에서는 역이라고 하지 않고, 막차를 모르는 까닭은 한 번만 쓴다', (tester) async {
      tall(tester);
      await tester.pumpWidget(detail(parse(hubsPlan()), '가나사거리 정류장'));
      expect(said('주차·도보 6분 · 정류장까지 210m'), findsOneWidget);
      expect(find.text('정류장까지'), findsOneWidget);
      expect(said('도보 1분 · 버스 대기 3분 · 1시간 10분 · 도착 정류장까지'), findsOneWidget);
      expect(saidPart('돌아오는 막차를 꼭 확인하세요'), findsOneWidget);
    });

    testWidgets('차 없이 가는 길은 첫 정류장에 닿는 시각을 적는다', (tester) async {
      tall(tester);
      final r = parse(hubsPlan());
      final b = r.baselines.firstWhere((b) => b.kind == 'transit_only');
      await tester.pumpWidget(appOf(BaselineScreen(baseline: b, route: b.route!, result: r)));
      Finder inRail(Finder f) => find.descendant(of: find.byType(RouteRail), matching: f);
      expect(inRail(said('도보 20분')), findsOneWidget); // 출발 줄
      for (final t in ['08:00', '08:20', '09:58']) {
        expect(inRail(find.text(t)), findsOneWidget, reason: t); // 집 · 터미널 · 도착
      }
      expect(inRail(said('버스 대기 15분 · 1시간 15분 · 도착 정류장까지')), findsOneWidget);
    });

    testWidgets('도착지 주차장을 몰라도 운전 시간은 보인다', (tester) async {
      tall(tester);
      final p = hubsPlan();
      ((p['baselines'] as List).first as Map)['route']['lot'] = null;
      final r = parse(p);
      final b = r.baselines.firstWhere((b) => b.kind == 'drive_through');
      await tester.pumpWidget(appOf(BaselineScreen(baseline: b, route: b.route!, result: r)));
      expect(said('운전 2시간 37분 · 78.3km'), findsOneWidget);
      expect(saidPart('도착지 근처 주차장 정보가 없어'), findsOneWidget);
    });

    testWidgets('예전 서버의 응답도 그대로 보인다', (tester) async {
      tall(tester);
      final old = jsonDecode(File('test/fixtures/plan_response.json').readAsStringSync()) as Map<String, dynamic>;
      expect(((old['options'] as List).first as Map)['station'], isNot(contains('label')));
      await tester.pumpWidget(list(old));
      expect(find.text('월롱역 경유'), findsOneWidget);
      expect(saidPart('주차장에서 역까지 도보'), findsNWidgets(2));
    });

    testWidgets('모르는 요금은 0원이라고 쓰지 않는다', (tester) async {
      tall(tester);
      final plan = hubsPlan();
      (option(plan, '가종합버스터미널')['cost'] as Map<String, dynamic>).addAll({
        'complete': false, 'missing': ['시외버스 요금'], 'missing_label': '시외버스 요금 별도', //
        'total': 780, 'transit': 0, 'transit_unknown': '시외버스',
      });
      await tester.pumpWidget(list(plan));
      expect(inCard('가종합버스터미널 경유', find.textContaining('시외버스 요금 별도', findRichText: true)), findsWidgets);
      await tester.pumpWidget(detail(parse(plan), '가종합버스터미널'));
      expect(find.text('0원'), findsNothing);
    });
  });

  group('환승하지 않는 쪽이 나을 때', () {
    Map<String, dynamic> transitWins() {
      final p = hubsPlan();
      setBaseline(p, 'transit_only', min: 70);
      return p;
    }

    testWidgets('대중교통만이 1순위 카드로 나오고 환승 경로는 2순위부터다', (tester) async {
      tall(tester);
      await tester.pumpWidget(list(transitWins()));
      expect(said('차 없이 대중교통만 이용하는 게 더 빨라요'), findsOneWidget);
      final cards = tester.widgetList<RankDisc>(find.byType(RankDisc)).map((d) => d.rank);
      expect(cards, [1, 2, 3, 4, 5]);
      final first = tester.getTopLeft(find.byType(BaselineCard)).dy;
      expect(first, lessThan(tester.getTopLeft(find.text('가나역 경유')).dy));
      expect(find.text('대중교통 경로 보기'), findsNothing); // 바로 아래 카드를 누르면 된다
      await tester.tap(find.text('대중교통만 이용'));
      await tester.pumpAndSettle();
      expect(find.byType(BaselineScreen), findsOneWidget);
      expect(said('차 없이 대중교통만 이용해요. 08:00 출발 → 09:58 도착'), findsOneWidget);
    });

    testWidgets('순위가 밀려도 자리 없어요는 서버의 순위로 묻는다', (tester) async {
      final r = parse(transitWins());
      Map<String, dynamic>? sent;
      await tester.pumpWidget(appOf(DetailScreen(
        option: r.options.first,
        result: r,
        settings: settings,
        alarms: _NoAlarms(),
        navigate: (_, _) async => true,
        api: ApiClient('http://x', client: MockClient((req) async {
          sent = jsonDecode(req.body) as Map<String, dynamic>;
          return jsonResponse({'detail': '저장된 계획이 없어요'}, 404);
        })),
      )));
      await tester.tap(find.byKey(const Key('no-space')));
      await tester.pumpAndSettle();
      expect(sent!['rank'], 1);
    });

    testWidgets('자가용이 더 경제적이면 그 경로로 가는 길을 보여준다', (tester) async {
      tall(tester);
      final p = hubsPlan();
      setBaseline(p, 'drive_through', cost: 5000);
      await tester.pumpWidget(list(p));
      expect(said('자가용으로 끝까지 가는 게 더 경제적이에요'), findsOneWidget);
      expect(tester.widgetList<RankDisc>(find.byType(RankDisc)).map((d) => d.rank), [1, 2, 3, 4]);
      await tester.tap(find.text('자가용 경로 보기'));
      await tester.pumpAndSettle();
      expect(find.byType(BaselineScreen), findsOneWidget);
      expect(find.text('도착지 주차장'), findsOneWidget);
    });

    testWidgets('환승이 나으면 고깔이 안내가 없다', (tester) async {
      tall(tester);
      await tester.pumpWidget(list(hubsPlan()));
      expect(find.byType(BaselineCard), findsNothing);
      expect(saidPart('더 경제적이에요'), findsNothing);
      expect(saidPart('더 빨라요'), findsNothing);
    });
  });

  group('조건에 맞는 환승 경로가 없을 때', () {
    Map<String, dynamic> none([Map<String, dynamic> more = const {}]) => hubsPlan()
      ..['options'] = <dynamic>[]
      ..addAll(more);

    List<String> kinds(WidgetTester tester) =>
        tester.widgetList<BaselineCard>(find.byType(BaselineCard)).map((c) => c.baseline.kind).toList();

    testWidgets('자가용과 대중교통 두 경로를 큰 카드로 안내한다', (tester) async {
      tall(tester);
      await tester.pumpWidget(list(none(), onRetry: () {}));
      expect(said('근처에 갈아탈 만한 곳이 없어요'), findsOneWidget);
      expect(saidPart('아래 두 경로 중에서 골라 보세요.'), findsOneWidget);
      expect(kinds(tester), ['transit_only', 'drive_through']); // 빠른 쪽 먼저
      expect(find.text('자가용으로 끝까지'), findsOneWidget); // 작은 비교 칸은 없다
      expect(find.text('대중교통만'), findsNothing);
      expect(find.text('더 빨라요'), findsOneWidget);
      expect(find.text('2시간 44분'), findsOneWidget);
      expect(find.text('1시간 58분'), findsOneWidget);
      expect(find.text('다시 찾아보기'), findsNothing); // 다시 찾아도 같다
      for (final title in ['자가용으로 끝까지', '대중교통만 이용']) {
        await tester.tap(find.text(title));
        await tester.pumpAndSettle();
        expect(find.byType(BaselineScreen), findsOneWidget, reason: title);
        await tester.tap(find.byType(BackButton));
        await tester.pumpAndSettle();
      }
    });

    testWidgets('저렴한 순이면 싼 쪽을 먼저 둔다', (tester) async {
      tall(tester);
      final p = none({'order': 'cheap'});
      setBaseline(p, 'drive_through', cost: 9000);
      await tester.pumpWidget(list(p));
      expect(kinds(tester), ['drive_through', 'transit_only']);
    });

    testWidgets('길찾기가 실패한 것이면 다시 찾을 수 있다', (tester) async {
      tall(tester);
      var retried = 0;
      await tester.pumpWidget(list(none({
        'skipped': [{'station': '가나역', 'reason': '길찾기 서버 오류'}],
      }), onRetry: () => retried++));
      expect(said('환승 경로를 계산하지 못했어요'), findsOneWidget);
      await tester.tap(find.text('다시 찾아보기'));
      expect(retried, 1);
    });

    testWidgets('한도를 다 썼으면 다시 찾기 단추를 두지 않는다', (tester) async {
      tall(tester);
      await tester.pumpWidget(list(none({
        'quota_exceeded': true,
        'skipped': [{'station': '가나역', 'reason': '한도'}],
        'notices': ['오늘 대중교통 조회 한도(카카오·TMAP)를 다 썼어요. 내일 다시 검색해 주세요.', '유가를 불러오지 못해 어림했어요.'],
      }), onRetry: () {}));
      expect(saidPart('한도를 다 썼어요'), findsOneWidget); // 고깔이 말풍선에만
      expect(said('유가를 불러오지 못해 어림했어요.'), findsOneWidget);
      expect(said('오늘은 환승 경로를 더 찾을 수 없어요'), findsOneWidget);
      expect(find.text('다시 찾아보기'), findsNothing);
    });

    testWidgets('막차가 끊겼으면 오류처럼 보이지 않게 시간 때문이라고 적는다', (tester) async {
      tall(tester);
      final p = none({'no_ride': ['가나역', '다라역'], 'depart_now': true});
      failBaseline(p, 'transit_only');
      (p['baselines'] as List).last['no_ride'] = true;
      await tester.pumpWidget(list(p, onRetry: () {}));
      expect(said('지금은 막차가 끊겨 갈아탈 수 없어요'), findsOneWidget);
      expect(kinds(tester), ['drive_through', 'transit_only']);
      expect(said('막차가 끊겨 탈 수 있는 전철과 버스가 없어요.'), findsOneWidget);
      expect(said('막차가 끊겨 뺀 곳: 가나역, 다라역'), findsOneWidget);
      expect(find.text('다시 찾아보기'), findsNothing);
    });

    testWidgets('한쪽 경로도 못 찾으면 그렇다고 적는다', (tester) async {
      tall(tester);
      final p = none();
      failBaseline(p, 'transit_only');
      await tester.pumpWidget(list(p, onRetry: () {}));
      expect(kinds(tester), ['drive_through', 'transit_only']);
      expect(saidPart('이 경로로 갈 수 있어요.'), findsOneWidget);
      expect(said('대중교통 경로를 찾지 못했어요.'), findsOneWidget);
      failBaseline(p, 'drive_through');
      await tester.pumpWidget(list(p, onRetry: () {}));
      expect(said('자동차 경로를 찾지 못했어요.'), findsOneWidget);
      expect(find.text('다시 찾아보기'), findsOneWidget);
    });
  });

  group('귀가 마감이 도착하기도 전에 지날 때', () {
    // 저녁에 나서는데 주차장이 일찍 닫거나 돌아오는 막차가 이르다

    testWidgets('환승 카드는 이미 지난 시각까지 출발하라고 하지 않는다', (tester) async {
      tall(tester);
      final plan = hubsPlan();
      (option(plan, '가나역')['deadline'] as Map)['leave_by'] = '2027-01-04T09:00'; // 09:21에 도착한다
      await tester.pumpWidget(list(plan));
      expect(inCard('가나역 경유', saidPart('도착하기 전에 귀가 마감(09:00)이 지나요')), findsOneWidget);
      expect(inCard('가나역 경유', saidPart('막차 기준 · 그날 안에 차를 찾지 못할 수 있어요')), findsOneWidget);
      expect(saidPart('까지 출발하세요'), findsNothing);
    });

    testWidgets('자가용으로 끝까지 가는 카드와 상세도 같다', (tester) async {
      tall(tester);
      final plan = hubsPlan()..['options'] = [];
      final drive = (plan['baselines'] as List).cast<Map<String, dynamic>>().firstWhere((b) => b['kind'] == 'drive_through');
      (drive['route'] as Map)['deadline'] = {
        'leave_by': '2027-01-04T10:30', // 10:44에 도착한다
        'last_train': null,
        'lot_close': '2027-01-04T10:40',
        'limited_by': 'lot_close',
        'basis': '주차장 운영 종료 10:40 기준',
        'text': '',
        'notes': <String>[],
      };
      await tester.pumpWidget(list(plan));
      expect(saidPart('도착하기 전에 귀가 마감(10:30)이 지나요'), findsOneWidget);
      expect(saidPart('까지 출발하세요'), findsNothing);
      await tester.tap(find.text('자가용으로 끝까지'));
      await tester.pumpAndSettle();
      expect(find.byType(BaselineScreen), findsOneWidget);
      expect(saidPart('10:30 · 도착하기 전에 지나요 (주차장 운영 종료 10:40 기준)'), findsOneWidget);
    });
  });

  group('결과 화면', () {
    Widget screen(Future<http.Response> Function(String order) answer) => appOf(ResultsScreen(
          settings: settings,
          query: _query,
          api: ApiClient('http://x', client: MockClient((req) => answer((jsonDecode(req.body) as Map)['order'] as String))),
        ));
    http.Response plan(String order) => jsonResponse(hubsPlan()..['order'] = order);

    testWidgets('다른 날에 돌아오면 귀가 예정에 날짜도 적는다', (tester) async {
      tall(tester);
      for (final (back, shown) in [
        ('2026-12-01T18:00', '귀가 예정 18:00'),
        ('2026-12-03T18:00', '귀가 예정 12월 3일(목) 18:00'),
      ]) {
        await tester.pumpWidget(
            list(hubsPlan()..addAll({'depart_at': '2026-12-01T08:00', 'stay_min': null, 'return_at': back})));
        expect(find.textContaining('출발 · $shown · '), findsOneWidget);
      }
    });

    testWidgets('한 정렬이 실패해도 다른 정렬로 돌아갈 수 있다', (tester) async {
      tall(tester);
      final asked = <String>[];
      var broken = true;
      await tester.pumpWidget(screen((order) async {
        asked.add(order);
        return order == 'cheap' && broken ? jsonResponse({'detail': '잠시 막혔어요'}, 502) : plan(order);
      }));
      await tester.pumpAndSettle();
      expect(find.text('가나역 경유'), findsOneWidget);
      await tester.tap(find.text('저렴한 순'));
      await tester.pumpAndSettle();
      expect(said('잠시 막혔어요'), findsOneWidget);
      await tester.tap(find.text('빠른 순'));
      await tester.pumpAndSettle();
      expect(find.text('가나역 경유'), findsOneWidget);
      expect(asked, ['fast', 'cheap']); // 받은 결과는 다시 묻지 않는다
      broken = false;
      await tester.tap(find.text('저렴한 순'));
      await tester.pumpAndSettle();
      expect(find.text('가나역 경유'), findsOneWidget);
      expect(asked, ['fast', 'cheap', 'cheap']);
    });

    testWidgets('첫 검색이 끝나기 전에는 정렬을 바꿔도 또 찾지 않는다', (tester) async {
      tall(tester);
      final gate = Completer<void>();
      final asked = <String>[];
      await tester.pumpWidget(screen((order) async {
        asked.add(order);
        await gate.future;
        return plan(order);
      }));
      await tester.pump();
      expect(saidPart('갈아탈 곳마다 운전·대중교통 시간을 계산하고 있어요.'), findsOneWidget);
      await tester.tap(find.text('저렴한 순'), warnIfMissed: false);
      await tester.pump();
      expect(asked, ['fast']);
      gate.complete();
      await tester.pumpAndSettle();
      expect(find.text('가나역 경유'), findsOneWidget);
    });

    testWidgets('알아볼 수 없는 응답이면 빈 화면 대신 다시 시도하게 한다', (tester) async {
      tall(tester);
      var bad = true;
      await tester.pumpWidget(screen((order) async => bad ? http.Response('<html>와이파이 로그인</html>', 200,
          headers: {'content-type': 'text/html; charset=utf-8'}) : plan(order)));
      await tester.pumpAndSettle();
      expect(saidPart('서버 응답을 읽지 못했어요'), findsOneWidget);
      bad = false;
      await tester.tap(find.text('다시 시도'));
      await tester.pumpAndSettle();
      expect(find.text('가나역 경유'), findsOneWidget);
    });
  });

  testWidgets('좁은 화면의 큰 글자에서도 시간과 비용이 붙지 않는다', (tester) async {
    tall(tester, 320);
    await tester.pumpWidget(MediaQuery.withClampedTextScaling(
        minScaleFactor: 1.3, maxScaleFactor: 1.3, child: list(hubsPlan())));
    expect(tester.getTopRight(find.text('1시간 21분')).dx, lessThan(tester.getTopLeft(find.text('22,660원')).dx));
  });

  testWidgets('새 화면도 좁은 폭과 큰 글자에서 넘치지 않는다', (tester) async {
    final transit = hubsPlan(), both = hubsPlan(), none = hubsPlan()..['options'] = <dynamic>[];
    setBaseline(transit, 'transit_only', min: 81);
    setBaseline(both, 'transit_only', min: 70, cost: 6000);
    setBaseline(both, 'drive_through', cost: 5000);
    final failed = hubsPlan()
      ..['options'] = <dynamic>[]
      ..['skipped'] = [{'station': '가종합버스터미널', 'reason': '길찾기 서버 오류'}];
    failBaseline(failed, 'transit_only');
    final r = parse(hubsPlan());
    Future<void> fits(String name, Widget screen) async {
      await tester.pumpWidget(MediaQuery.withClampedTextScaling(minScaleFactor: 1.3, maxScaleFactor: 1.3, child: screen));
      await tester.pump();
      expect(tester.takeException(), isNull, reason: name);
    }

    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    for (final height in [640.0, 6000.0]) {
      tester.view.physicalSize = Size(320, height);
      for (final (name, plan) in [
        ('환승', hubsPlan()), ('대중교통만 1순위', transit), ('안내 둘', both), ('후보 없음', none), ('실패', failed), //
      ]) {
        await fits('$name $height', list(plan, onRetry: () {}));
      }
      for (final o in r.options) {
        await fits('${o.station.label} $height', detail(r, o.station.label));
      }
      for (final b in r.baselines) {
        await fits('${b.kind} $height', appOf(BaselineScreen(baseline: b, route: b.route!, result: r)));
      }
    }
  });
}
