/// 노선도에 그릴 구간: 운전 → 주차·도보 → 타는 구간들 → 도착.
/// 결과 목록의 가로 띠와 경로 상세의 세로 노선도가 같이 쓴다.
library;

import 'models.dart';

/// 지하철·버스·기차 한 번 타는 구간
class RideLeg {
  final String kind; // subway | bus | train | other
  final String name; // '4호선', 'GTX-A', '버스 900', 'KTX-산천 606'
  final String start; // 타는 역·정류장
  final String end; // 내리는 역·정류장
  final int minutes; // 타고 가는 시간
  final int waitMin; // 타기 전 대기
  final int walkBefore; // 타기 전에 걷는 시간 (역 안·갈아타기 도보)
  final String busType; // 버스 색 구분 (TransitStep.busType)
  final DateTime? startAt; // 앞 구간이 끝나 이 구간으로 걷거나 기다리기 시작하는 시각 (예전 서버면 null)
  final String? departAt; // 기차가 떠나는·닿는 시각 'HH:MM'
  final String? arriveAt;

  const RideLeg({
    required this.kind,
    required this.name,
    required this.start,
    required this.end,
    required this.minutes,
    this.waitMin = 0,
    this.walkBefore = 0,
    this.busType = '',
    this.startAt,
    this.departAt,
    this.arriveAt,
  });

  /// 타는 곳에서 내릴 때까지 (대기 포함). 띠 글자에 쓴다.
  int get rideMin => waitMin + minutes;
}

class RouteLegs {
  final int driveMin;
  final int parkMin; // 주차·도보
  final int transitMin; // 서버가 준 대중교통 전체 시간 (도보·대기 포함)
  final List<RideLeg> rides;
  final int walkAfter; // 내려서 도착지까지 걷는 시간

  const RouteLegs({
    required this.driveMin,
    required this.parkMin,
    required this.transitMin,
    required this.rides,
    this.walkAfter = 0,
  });

  /// 띠 길이를 정하는 시간. 주차 칸은 P 표시 폭이 정해져 있어 빼고 잰다.
  int get spanMin => driveMin + transitMin;

  /// 차를 몰고 주차하는 경로인지 (대중교통만이면 아니다)
  bool get parks => driveMin > 0 || parkMin > 0;
}

/// 구간 시간과 대중교통 구간으로 노선도를 만든다. 구간 정보가 없으면 대중교통을 한 덩어리(fallbackName)로 그린다.
RouteLegs buildLegs({
  required int driveMin,
  required int parkMin,
  required int transitMin,
  TransitInfo? transit,
  String fallbackName = '대중교통',
  String fallbackStart = '',
}) {
  final rides = <RideLeg>[];
  var walk = 0;
  DateTime? startAt;
  for (final s in transit?.steps ?? const <TransitStep>[]) {
    startAt ??= s.startAt;
    if (s.kind == 'walk') {
      walk += s.minutes;
      continue;
    }
    rides.add(RideLeg(
      kind: s.kind,
      name: s.name.isNotEmpty ? s.name : (s.kind == 'bus' ? '버스' : '대중교통'),
      start: s.start,
      end: s.end,
      minutes: s.minutes,
      waitMin: s.waitMin ?? (rides.isEmpty ? transit!.firstWaitMin : 0),
      walkBefore: walk,
      busType: s.busType,
      startAt: startAt,
      departAt: s.departAt,
      arriveAt: s.arriveAt,
    ));
    walk = 0;
    startAt = null;
  }
  if (rides.isEmpty && transit == null && transitMin > 0) {
    // 구간 정보가 없는 응답이면 한 덩어리로 그린다
    rides.add(RideLeg(kind: 'other', name: fallbackName, start: fallbackStart, end: '', minutes: transitMin));
  }
  return RouteLegs(driveMin: driveMin, parkMin: parkMin, transitMin: transitMin, rides: rides, walkAfter: walk);
}

int _leg(List<TimelineLeg> timeline, String kind) =>
    timeline.where((l) => l.kind == kind).fold(0, (a, l) => a + l.minutes);

RouteLegs routeLegs(PlanOption o) => buildLegs(
      driveMin: _leg(o.timeline, 'drive'),
      parkMin: _leg(o.timeline, 'park_walk'),
      transitMin: _leg(o.timeline, 'transit'),
      transit: o.transit,
      fallbackName: o.station.lines.isNotEmpty ? o.station.lines.first : '대중교통',
      fallbackStart: o.station.name,
    );

/// 비교 기준(자가용으로 끝까지 · 대중교통만)의 노선도
RouteLegs baselineLegs(BaselineRoute r) => buildLegs(
      driveMin: _leg(r.timeline, 'drive'),
      parkMin: _leg(r.timeline, 'park_walk'),
      transitMin: _leg(r.timeline, 'transit'),
      transit: r.transit,
    );

/// 경로에 나오는 노선 (같은 노선은 한 번). 버스와 기차는 번호 없이 종류로 묶고, 색은 처음 타는 것으로 한다.
List<({String kind, String name, String busType})> routeLines(RouteLegs legs) {
  final seen = <String>{};
  final out = <({String kind, String name, String busType})>[];
  for (final r in legs.rides) {
    final name = rideKind(r);
    if (seen.add(name)) out.add((kind: r.kind, name: name, busType: r.busType));
  }
  return out;
}

/// 무엇을 타는지 한 낱말로: '4호선', 'KTX-산천', 'M버스' · '광역버스' · '시외버스' · '고속버스' · '버스'
String rideKind(RideLeg r) => switch (r.kind) {
      'train' => r.name.split(' ').first,
      'bus' => switch (r.busType) {
          'intercity' => r.name.startsWith('고속') ? '고속버스' : '시외버스',
          'express' => r.name.startsWith(RegExp(r'버스 [Mm]\d')) ? 'M버스' : '광역버스',
          _ => '버스',
        },
      _ => r.name,
    };

/// '월롱' → '월롱역'. 버스 정류장은 그대로 둔다.
String stopName(RideLeg r, String name) =>
    (r.kind == 'subway' || r.kind == 'train') && name.isNotEmpty && !name.endsWith('역') ? '$name역' : name;
