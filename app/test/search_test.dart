import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:transfer_parking/api.dart';
import 'package:transfer_parking/main.dart';
import 'package:transfer_parking/models.dart';
import 'package:transfer_parking/screens/results_screen.dart';
import 'package:transfer_parking/screens/search_screen.dart';

import 'support.dart';

void main() {
  setUpAll(loadFonts);

  testWidgets('날짜와 시각 고르기 창이 한국어로 나온다', (tester) async {
    await tester.pumpWidget(TransferParkingApp(settings: await testSettings()));
    await tester.tap(find.text('지금 출발'));
    await tester.pumpAndSettle();
    expect(find.text('날짜 선택'), findsOneWidget);
    expect(find.text('취소'), findsOneWidget);
    await tester.tap(find.text('확인'));
    await tester.pumpAndSettle();
    expect(find.text('시간 선택'), findsOneWidget);
    expect(find.text('오전'), findsOneWidget);
  });

  /// 두 곳을 좌표로 넣는다
  Future<void> enterPlaces(WidgetTester tester, String origin, String dest) async {
    for (final (hint, at) in [('어디서 출발하세요?', origin), ('어디로 가세요?', dest)]) {
      await tester.tap(find.text(hint));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), at);
      await tester.pump(const Duration(milliseconds: 400));
      await tester.tap(find.widgetWithText(ListTile, at));
      await tester.pumpAndSettle();
    }
  }

  /// 찾기를 눌렀을 때 결과로 넘어가지 않고 message로 알려주는지
  Future<void> refuses(WidgetTester tester, String message) async {
    await tester.ensureVisible(find.text('환승 경로 찾기'));
    await tester.tap(find.text('환승 경로 찾기'));
    await tester.pump();
    expect(find.text(message), findsOneWidget);
    expect(find.byType(ResultsScreen), findsNothing);
  }

  testWidgets('출발지와 도착지가 같으면 찾지 않고 알려준다', (tester) async {
    await tester.pumpWidget(appOf(SearchScreen(settings: await testSettings())));
    await enterPlaces(tester, '37.5547,126.9707', '37.5547,126.9707');
    await refuses(tester, '출발지와 도착지가 같아요. 한 곳을 바꿔 주세요.');
  });

  testWidgets('글자를 크게 써도 고른 장소의 이름과 주소가 줄 밖으로 넘치지 않는다', (tester) async {
    tester.platformDispatcher.textScaleFactorTestValue = 1.3;
    addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
    final settings = await testSettings();
    const hospital = {'name': '중앙대학교병원', 'address': '서울 동작구 흑석로 102', 'lat': 37.5, 'lng': 127.0, 'kind': 'place'};
    await http.runWithClient(() async {
      await tester.pumpWidget(appOf(SearchScreen(settings: settings)));
      await tester.tap(find.text('어디로 가세요?'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField), '중앙대');
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pumpAndSettle();
      await tester.tap(find.text('중앙대학교병원'));
      await tester.pumpAndSettle();
    }, () => MockClient((_) async => jsonResponse({'items': [hospital], 'notice': null})));
    expect(find.text('서울 동작구 흑석로 102'), findsOneWidget);
    expect(tester.takeException(), isNull); // 넘치면 오류가 난다
  });

  group('골라 둔 시각이 그사이 맞지 않게 되면', () {
    late DateTime now;

    Future<void> open(WidgetTester tester, {int hour = 9}) async {
      now = DateTime(2027, 1, 4, hour);
      await tester.pumpWidget(appOf(SearchScreen(settings: await testSettings(), clock: () => now)));
      await enterPlaces(tester, '36.9925,127.0850', '37.5547,126.9707');
    }

    /// 달력(day를 주면 그날)과 시계를 차례로 확인한다
    Future<void> pick(WidgetTester tester, String tile, {int? day}) async {
      await tester.tap(find.text(tile));
      await tester.pumpAndSettle();
      if (day != null) await tester.tap(find.text('$day'));
      for (var i = 0; i < 2; i++) {
        await tester.tap(find.text('확인'));
        await tester.pumpAndSettle();
      }
    }

    testWidgets('출발 시각이 지났으면 서버 오류 대신 바로 알려준다', (tester) async {
      await open(tester);
      await pick(tester, '지금 출발'); // 처음 값은 30분 뒤
      expect(find.textContaining('9:30'), findsOneWidget);
      now = DateTime(2027, 1, 4, 10);
      await refuses(tester, '출발 시각이 이미 지났어요. 다시 골라 주세요.');
    });

    testWidgets('오전과 오후를 헷갈려 지난 시각을 고르면 지금 출발로 바뀐다고 알려준다', (tester) async {
      await open(tester, hour: 13);
      await tester.tap(find.text('지금 출발'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('확인'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('오전')); // 처음 값은 오후 1시 30분
      await tester.tap(find.text('확인'));
      await tester.pumpAndSettle();
      expect(find.text('지금 출발'), findsOneWidget);
      expect(find.text('이미 지난 시각이라 지금 출발로 찾을게요.'), findsOneWidget);
    });

    for (final (width, scale) in [(360.0, 1.0), (390.0, 1.3)]) {
      testWidgets('며칠 뒤로 잡아도 고른 시각이 잘리지 않는다 (폭 $width, 글자 $scale배)', (tester) async {
        tester.view.physicalSize = Size(width, 900);
        tester.view.devicePixelRatio = 1;
        tester.platformDispatcher.textScaleFactorTestValue = scale;
        addTearDown(tester.view.reset);
        addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
        now = DateTime(2027, 1, 4, 9);
        await tester.pumpWidget(appOf(SearchScreen(settings: await testSettings(), clock: () => now)));
        await pick(tester, '지금 출발', day: 14);
        await pick(tester, '귀가 예정 (선택)', day: 16);
        for (final when in ['1월 14일(목) 09:30', '1월 16일(토) 18:00']) {
          final text = find.descendant(of: find.text(when), matching: find.byType(RichText));
          expect(tester.renderObject<RenderParagraph>(text).didExceedMaxLines, isFalse, reason: when);
        }
      });
    }

    testWidgets('출발을 귀가 예정보다 늦게 바꾸면 귀가 시각이 지났다고 하지 않는다', (tester) async {
      await open(tester);
      await pick(tester, '귀가 예정 (선택)'); // 처음 값은 그날 18시
      await pick(tester, '지금 출발', day: 5);
      await refuses(tester, '귀가 예정 시각이 출발 시각보다 빨라요. 다시 골라 주세요.');
    });

    testWidgets('날이 바뀐 뒤에도 달력이 열린다', (tester) async {
      await open(tester);
      await pick(tester, '지금 출발');
      await pick(tester, '귀가 예정 (선택)');
      now = DateTime(2027, 2, 20, 8);
      await pick(tester, '출발');
      expect(tester.takeException(), isNull);
      await pick(tester, '귀가 예정 (선택)');
      expect(tester.takeException(), isNull);
    });
  });

  group('서버가 입력을 받지 않으면 영어 설명 대신 우리말로 알려준다', () {
    Future<String> messageFor(Object body) async {
      final api = ApiClient('http://test', client: MockClient((_) async => jsonResponse(body, 422)));
      const abroad = Place(name: '현재 위치', lat: 37.42, lng: -122.08, kind: 'current');
      const seoul = Place(name: '서울역', lat: 37.55, lng: 126.97, kind: 'station');
      try {
        await api.plan(const PlanQuery(origin: abroad, dest: seoul, kmPerL: 12, fuel: 'gasoline'));
      } on ApiException catch (e) {
        return e.message;
      }
      fail('오류가 나지 않았다');
    }

    Map<String, dynamic> invalid(List<Object> loc) => {
          'detail': [
            {'type': 'greater_than_equal', 'loc': loc, 'msg': 'Input should be greater than or equal to 124'}
          ]
        };

    test('국내가 아닌 곳', () async {
      expect(await messageFor(invalid(['body', 'origin', 'lng'])), startsWith('국내에 있는 곳만 찾을 수 있어요.'));
    });

    test('그 밖의 값', () async {
      expect(await messageFor(invalid(['body', 'km_per_l'])), '입력값을 확인해 주세요.');
    });
  });
}
