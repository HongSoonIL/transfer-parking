import 'package:flutter_test/flutter_test.dart';
import 'package:transfer_parking/advice.dart';
import 'package:transfer_parking/format.dart';
import 'package:transfer_parking/models.dart';

import 'support.dart';

/// 기본 값: 가나역(KTX) 81분 22,660원 · 가나사거리 정류장 101분 8,340원 · 터미널 110분 16,980원 · 전철역 126분 9,080원,
/// 자가용으로 끝까지 164분 72,987원, 대중교통만 118분 16,200원
Advice advise(void Function(Map<String, dynamic> plan) change, {String order = 'fast'}) {
  final plan = hubsPlan()..['order'] = order;
  change(plan);
  return Advice.of(parse(plan));
}

void main() {
  test('환승이 나으면 아무 말도 하지 않는다', () {
    final a = advise((_) {});
    expect(a.first, isNull);
    expect(a.notes, isEmpty);
  });

  group('대중교통만 타는 게 더 빠를 때', () {
    test('1순위로 올리고 얼마나 빠른지 적는다', () {
      final a = advise((p) => setBaseline(p, 'transit_only', min: 70));
      expect(a.first?.kind, 'transit_only');
      expect(a.notes.single.title, '차 없이 대중교통만 이용하는 게 더 빨라요');
      expect(a.notes.single.body, '가장 빠른 환승 경로(가나역)보다 11분 빠르고 왕복 6,460원 덜 들어요.');
    });

    test('돈이 더 들면 더 든다고 적는다', () {
      final a = advise((p) => setBaseline(p, 'transit_only', min: 10, cost: 30000));
      expect(a.notes.single.body, '가장 빠른 환승 경로(가나역)보다 1시간 11분 빠르고 왕복 7,340원 더 들어요.');
    });

    test('시간이 같으면 더 쌀 때만 올린다', () {
      final a = advise((p) => setBaseline(p, 'transit_only', min: 81));
      expect(a.first, isNotNull);
      expect(a.notes.single.title, '차 없이 대중교통만 이용해도 걸리는 시간이 같아요');
      expect(a.notes.single.body, startsWith('가장 빠른 환승 경로(가나역)와 걸리는 시간이 같고 왕복 6,460원 덜 들어요.'));
      expect(advise((p) => setBaseline(p, 'transit_only', min: 81, cost: 30000)).notes, isEmpty);
      // 요금을 모르면 더 싸다고 할 수 없다
      expect(advise((p) => setBaseline(p, 'transit_only', min: 81, cost: 0, complete: false)).notes, isEmpty);
    });

    test('요금을 모르면 돈 이야기는 하지 않는다', () {
      final a = advise((p) => setBaseline(p, 'transit_only', min: 70, cost: 0, complete: false));
      expect(a.first, isNotNull);
      expect(a.notes.single.body, '가장 빠른 환승 경로(가나역)보다 11분 빨라요.');
    });

    test('대기를 모르는 시내버스를 타면 그 시간이 빠졌다고 알려준다', () {
      final a = advise((p) {
        setBaseline(p, 'transit_only', min: 70);
        final steps = ((p['baselines'] as List)[1]['route']['transit']['steps'] as List).cast<Map<String, dynamic>>();
        steps.firstWhere((s) => s['kind'] == 'bus').addAll({'bus_type': 'city', 'name': '버스 7', 'wait_min': 0});
      });
      expect(a.notes.single.body, endsWith('다만 버스를 기다리는 시간은 빠져 있어요.'));
    });

    test('끝까지 운전하는 게 그보다도 빠르면 대중교통만이 가장 빠른 것처럼 말하지 않는다', () {
      final a = advise((p) {
        setBaseline(p, 'transit_only', min: 65);
        setBaseline(p, 'drive_through', min: 45);
      });
      expect(a.first?.kind, 'transit_only'); // 환승 경로보다는 빠르므로 1순위 카드는 그대로
      expect(a.notes.single.title, '이번에는 갈아타지 않는 게 더 빨라요');
      expect(a.notes.single.body,
          '자가용으로 끝까지 가면 45분, 대중교통만 이용하면 1시간 05분 걸려요. 가장 빠른 환승 경로(가나역)는 1시간 21분이에요.');
      // 3분도 차이 나지 않으면 비슷한 것이다
      final close = advise((p) {
        setBaseline(p, 'transit_only', min: 65);
        setBaseline(p, 'drive_through', min: 63);
      });
      expect(close.notes.single.title, '차 없이 대중교통만 이용하는 게 더 빨라요');
    });

    test('저렴한 순에서는 요금도 가장 쌀 때만 1순위로 올린다', () {
      final dear = advise((p) => setBaseline(p, 'transit_only', min: 70), order: 'cheap'); // 정류장 환승 8,340원이 더 싸다
      expect(dear.first, isNull);
      expect(dear.notes.single.target.kind, 'transit_only');
      final cheap = advise((p) => setBaseline(p, 'transit_only', min: 70, cost: 5000), order: 'cheap');
      expect(cheap.first?.kind, 'transit_only');
    });
  });

  group('끝까지 운전하는 게 더 쌀 때', () {
    test('얼마를 아끼고 얼마나 더 걸리는지 적는다', () {
      final a = advise((p) => setBaseline(p, 'drive_through', cost: 5000));
      expect(a.first, isNull); // 순위는 바꾸지 않는다
      expect(a.notes.single.title, '자가용으로 끝까지 가는 게 더 경제적이에요');
      expect(a.notes.single.body, '가장 저렴한 환승 경로(가나사거리 정류장)보다 왕복 3,340원 덜 들어요. 대신 1시간 03분 더 걸려요.');
    });

    test('빠르기까지 하거나 비슷하면 그렇게 적는다', () {
      expect(advise((p) => setBaseline(p, 'drive_through', cost: 5000, min: 90)).notes.single.body, endsWith('시간도 11분 덜 걸려요.'));
      expect(advise((p) => setBaseline(p, 'drive_through', cost: 5000, min: 102)).notes.single.body, endsWith('걸리는 시간은 비슷해요.'));
    });

    test('500원도 차이 나지 않거나 도착지 주차비를 모르면 말하지 않는다', () {
      expect(advise((p) => setBaseline(p, 'drive_through', cost: 8000)).notes, isEmpty);
      expect(advise((p) => setBaseline(p, 'drive_through', cost: 1000, complete: false)).notes, isEmpty);
    });

    test('가장 저렴한 환승 경로의 요금을 다 모르면 차이가 더 크다고 적는다', () {
      final a = advise((p) {
        setBaseline(p, 'drive_through', cost: 5000);
        (option(p, '가나사거리 정류장')['cost'] as Map)['complete'] = false;
      });
      expect(a.notes.single.body, contains('왕복 3,340원 넘게 덜 들어요.'));
    });
  });

  test('둘 다 해당하면 대중교통만이 자가용보다도 쌀 때는 대중교통 이야기만 한다', () {
    final only = advise((p) {
      setBaseline(p, 'transit_only', min: 70, cost: 4000);
      setBaseline(p, 'drive_through', cost: 5000);
    });
    expect(only.notes.map((n) => n.target.kind), ['transit_only']);
    final both = advise((p) {
      setBaseline(p, 'transit_only', min: 70, cost: 6000);
      setBaseline(p, 'drive_through', cost: 5000);
    });
    expect(both.notes.map((n) => n.target.kind), ['transit_only', 'drive_through']);
  });

  group('보여줄 환승 경로가 없을 때', () {
    PlanResult none([Map<String, dynamic> more = const {}]) => parse(hubsPlan()
      ..['options'] = <dynamic>[]
      ..addAll(more));

    test('안내는 큰 카드가 맡는다', () => expect(Advice.of(none()).notes, isEmpty));

    test('까닭을 적는다', () {
      expect(whyNoOptions(none()).title, '근처에 갈아탈 만한 곳이 없어요');
      final worse = whyNoOptions(none({'dominated': ['탄현역', '일산역', '대곡역', '능곡역']}));
      expect(worse.title, '이번에는 갈아타지 않는 게 나아요');
      expect(worse.body, startsWith('탄현역·일산역·대곡역 등 4곳에서 갈아타면'));
      expect(whyNoOptions(none({'skipped': [{'station': '탄현역', 'reason': 'HTTP 500'}]})).title, '환승 경로를 계산하지 못했어요');
      expect(whyNoOptions(none({'quota_exceeded': true, 'dominated': ['탄현역']})).body, contains('한도'));
    });

    test('막차가 끊긴 시각이면 오류가 아니라 시간 때문이라고 적는다', () {
      const late = {'no_ride': ['탄현역', '일산역'], 'dominated': ['대곡역'], 'depart_now': true};
      final now = whyNoOptions(none(late));
      expect(now.title, '지금은 막차가 끊겨 갈아탈 수 없어요');
      expect(now.body, contains('아침 5시 30분 뒤에 출발하면'));
      expect(whyNoOptions(none({...late, 'depart_now': false})).title, startsWith('그 시각에는'));
      // 낮에 한 곳만 그런 것이면 다른 까닭을 말한다
      expect(whyNoOptions(none({...late, 'no_ride': ['임진강역']})).title, '이번에는 갈아타지 않는 게 나아요');
    });

    test('대신 갈 수 있는 경로 수에 맞춰 말한다', () {
      expect(whyNoOptions(none()).body, endsWith('아래 두 경로 중에서 골라 보세요.'));
      final one = hubsPlan()..['options'] = <dynamic>[];
      failBaseline(one, 'transit_only');
      expect(whyNoOptions(parse(one)).body, endsWith('이 경로로 갈 수 있어요.'));
      failBaseline(one, 'drive_through');
      expect(whyNoOptions(parse(one)).body, endsWith('정류장을 찾지 못했어요.'));
    });

    test('두 경로에 더 빠른 쪽과 더 저렴한 쪽을 표시한다', () {
      final r = none();
      final drive = baselineOf(r, 'drive_through')!, transit = baselineOf(r, 'transit_only')!;
      expect(winsOver(transit, drive), ['더 빨라요', '더 저렴해요']);
      expect(winsOver(drive, transit), isEmpty);
      expect(winsOver(drive, null), isEmpty);
    });
  });

  test('확률 표현을 쓰지 않는다', () {
    final texts = [
      for (final order in ['fast', 'cheap'])
        for (final min in [10, 70, 81])
          ...advise((p) {
            setBaseline(p, 'transit_only', min: min);
            setBaseline(p, 'drive_through', cost: 3000);
          }, order: order)
              .notes
              .expand((n) => [n.title, n.body]),
    ];
    expect(texts, isNotEmpty);
    for (final t in texts) {
      expect(t, isNot(matches(RegExp(r'확률|퍼센트|\d+\s*%'))));
    }
  });

  test('아는 요금이 없으면 0원이라고 쓰지 않는다', () {
    expect(costText(0, complete: false), '요금 정보 없음');
    expect(costText(0, complete: true), '0원');
    expect(costText(12000, complete: false), '12,000원');
    expect(fareText(5300, ''), '5,300원');
    expect(fareText(5300, '시외버스'), '5,300원 + 시외버스 요금');
    expect(fareText(0, '대중교통'), '요금 정보 없음');
  });
}
