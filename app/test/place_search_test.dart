import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/testing.dart';
import 'package:material_ui/material_ui.dart';
import 'package:transfer_parking/api.dart';
import 'package:transfer_parking/models.dart';
import 'package:transfer_parking/screens/place_search_screen.dart';

import 'support.dart';

const _univ = {'name': '중앙대학교', 'address': '서울 동작구', 'lat': 37.5, 'lng': 126.95, 'kind': 'place'};

void main() {
  test('아직 덜 친 끝 글자는 빼고 찾는다', () {
    expect(searchText('중앙ㄷ'), '중앙');
    expect(searchText(' 중앙대 ㅎ'), '중앙대');
    expect(searchText('ㅈ'), '');
    expect(searchText('GTX 운정'), 'GTX 운정');
    expect(searchText('37.5, 127.0'), '37.5, 127.0');
  });

  testWidgets('typing survives a search: same input, same IME composition', (tester) async {
    final gate = Completer<void>();
    final api = ApiClient('http://test', client: MockClient((req) async {
      await gate.future;
      return jsonResponse({'items': [], 'notice': null});
    }));
    await tester.pumpWidget(appOf(PlaceSearchScreen(api: api, title: '도착지')));
    await tester.pump();
    const composing = TextEditingValue(
        text: '중앙', selection: TextSelection.collapsed(offset: 2), composing: TextRange(start: 0, end: 2));
    tester.testTextInput.updateEditingValue(composing);
    await tester.pump();
    final before = tester.state<EditableTextState>(find.byType(EditableText));
    tester.testTextInput.log.clear();

    await tester.pump(const Duration(milliseconds: 400)); // 검색 시작 (불러오는 중)
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    expect(identical(tester.state<EditableTextState>(find.byType(EditableText)), before), isTrue,
        reason: '불러오는 동안 입력창이 새로 만들어지면 한글 조합이 끊긴다');
    gate.complete();
    await tester.pumpAndSettle(); // 검색 끝
    expect(find.byType(LinearProgressIndicator), findsNothing);
    expect(identical(tester.state<EditableTextState>(find.byType(EditableText)), before), isTrue);
    expect(before.textEditingValue, composing);
    expect(tester.testTextInput.log.map((c) => c.method), isNot(contains('TextInput.clearClient')));
    expect(tester.testTextInput.log.map((c) => c.method), isNot(contains('TextInput.setClient')));
  });

  group('검색', () {
    late List<String> asked;
    late Map<String, Object> answers;
    Place? picked;

    setUp(() {
      asked = [];
      answers = {};
      picked = null;
    });

    Future<void> open(WidgetTester tester) async {
      final api = ApiClient('http://test', client: MockClient((req) async {
        final q = req.url.queryParameters['q']!;
        asked.add(q);
        final a = answers[q];
        return a == null ? jsonResponse({'detail': '잠시 막혔어요'}, 500) : jsonResponse({'items': a, 'notice': null});
      }));
      await tester.pumpWidget(appOf(Builder(
        builder: (context) => TextButton(
          onPressed: () async => picked = await Navigator.of(context)
              .push<Place>(MaterialPageRoute(builder: (_) => PlaceSearchScreen(api: api, title: '도착지'))),
          child: const Text('열기'),
        ),
      )));
      await tester.tap(find.text('열기'));
      await tester.pumpAndSettle();
    }

    Future<void> type(WidgetTester tester, String text) async {
      await tester.enterText(find.byType(TextField), text);
      await tester.pump(const Duration(milliseconds: 400));
      await tester.pumpAndSettle();
    }

    testWidgets('글자를 이어 쳐도 같은 말을 두 번 묻지 않는다', (tester) async {
      answers = {'중앙': [_univ], '중앙대': [_univ]};
      await open(tester);
      await type(tester, '중앙');
      await type(tester, '중앙ㄷ'); // 다음 글자를 치는 중
      expect(find.text('중앙대학교'), findsOneWidget); // 결과가 깜빡이며 사라지지 않는다
      await type(tester, '중앙대');
      await tester.testTextInput.receiveAction(TextInputAction.search); // 키보드의 검색 버튼
      await tester.pumpAndSettle();
      expect(asked, ['중앙', '중앙대']);
      expect(tester.widget<EditableText>(find.byType(EditableText)).controller.text, '중앙대');
      await tester.tap(find.text('중앙대학교'));
      await tester.pumpAndSettle();
      expect(picked?.name, '중앙대학교');
    });

    testWidgets('결과가 없으면 없다고 알려준다', (tester) async {
      answers = {'없는곳': const []};
      await open(tester);
      await type(tester, '없는곳');
      expect(find.text("'없는곳' 검색 결과가 없어요"), findsOneWidget);
      await type(tester, '');
      expect(find.textContaining('검색 결과가 없어요'), findsNothing);
    });

    testWidgets('실패하면 이유를 보여주고 같은 말로 다시 찾을 수 있다', (tester) async {
      await open(tester);
      await type(tester, '중앙');
      expect(said('잠시 막혔어요'), findsOneWidget);
      answers = {'중앙': [_univ]};
      await tester.testTextInput.receiveAction(TextInputAction.search);
      await tester.pumpAndSettle();
      expect(said('잠시 막혔어요'), findsNothing);
      expect(find.text('중앙대학교'), findsOneWidget);
      expect(asked, ['중앙', '중앙']);
    });
  });
}
