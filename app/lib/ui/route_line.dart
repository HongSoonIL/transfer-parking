import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../route_legs.dart';
import 'icons.dart';
import 'lines.dart';
import 'theme.dart';

/// 노선도 문법 (최종안, 시안 A에서 가져옴): 출발 점 · 운전 점선 · 초록 P · 노선 색 실선 · 도착 고리.
/// 결과 목록의 가로 띠(RouteStrip)와 경로 상세의 세로 노선도(RouteRail)가 이 붓 한 벌로 그린다.
abstract final class RouteBrush {
  static void startDot(Canvas c, Offset o, {double r = 4.5}) => c.drawCircle(o, r, Paint()..color = AppColors.ink);

  /// 운전·도보 점선: 둥근 점을 일정 간격으로 찍는다
  static void dots(Canvas c, Offset a, Offset b, {double r = 1.9, double step = 7.3, Color color = AppColors.faint}) {
    final d = (b - a).distance;
    if (d <= 0) return;
    final p = Paint()..color = color;
    final n = math.max(1, (d / step).floor());
    for (var i = 0; i <= n; i++) {
      c.drawCircle(Offset.lerp(a, b, i / n)!, r, p);
    }
  }

  static void solid(Canvas c, Offset a, Offset b, Color color, double width) => c.drawLine(
      a,
      b,
      Paint()
        ..color = color
        ..strokeWidth = width
        ..strokeCap = StrokeCap.round);

  static void ring(Canvas c, Offset o, Color color, {double r = 5.2, double stroke = 3}) {
    c.drawCircle(o, r, Paint()..color = Colors.white);
    c.drawCircle(
        o,
        r,
        Paint()
          ..color = color
          ..style = PaintingStyle.stroke
          ..strokeWidth = stroke);
  }

  static void pBox(Canvas c, Offset center, {double size = 24}) {
    final rect = Rect.fromCenter(center: center, width: size, height: size);
    c.drawRRect(RRect.fromRectAndRadius(rect, Radius.circular(size * 7 / 24)), Paint()..color = AppColors.brand);
    final tp = TextPainter(
      text: TextSpan(
          text: 'P',
          style: TextStyle(
              fontFamily: kPretendard, fontSize: size * 15 / 24, fontWeight: FontWeight.w800, color: Colors.white)),
      textDirection: TextDirection.ltr,
    )..layout();
    tp.paint(c, center - Offset(tp.width / 2, tp.height / 2));
    tp.dispose();
  }
}

class _Label {
  final String full;
  final String compact;
  final Color color;
  final double center;
  final double weight; // 자리가 모자라면 짧은 구간 글자부터 뺀다
  _Label(this.full, this.compact, this.color, this.center, this.weight);
}

/// 결과 목록의 가로 노선도 띠. 후보끼리 같은 눈금(scaleMin)이라 오래 걸리는 경로일수록 띠가 길다.
/// 주차하지 않는 경로(대중교통만)는 운전 점선과 P 없이 그린다.
class RouteStrip extends StatelessWidget {
  final RouteLegs legs;
  final int scaleMin;
  const RouteStrip({super.key, required this.legs, required this.scaleMin});

  String get _spoken => [
        if (legs.parks) ...['운전 ${hm(legs.driveMin)}', '주차 ${hm(legs.parkMin)}'],
        for (final r in legs.rides) '${r.name} ${hm(r.rideMin)}',
      ].join(', ');

  @override
  Widget build(BuildContext context) => Semantics(
        label: '경로: $_spoken',
        child: SizedBox(
          height: 46,
          width: double.infinity,
          child: CustomPaint(painter: _StripPainter(legs, scaleMin)),
        ),
      );
}

class _StripPainter extends CustomPainter {
  final RouteLegs legs;
  final int scaleMin;
  _StripPainter(this.legs, this.scaleMin);

  static const _y = 12.0;
  static const _labelStyle = TextStyle(fontFamily: kPretendard, fontSize: 12, fontWeight: FontWeight.w700);

  @override
  void paint(Canvas canvas, Size size) {
    final w = size.width;
    final unit = math.max(0.3, (w - 13 - 35 - 8) / math.max(1, scaleMin));
    final driveEnd = 13 + legs.driveMin * unit;
    final pLeft = driveEnd + 7;
    final tStart = legs.parks ? pLeft + 28 : 18.0;
    final tEnd = tStart + legs.transitMin * unit;

    RouteBrush.startDot(canvas, const Offset(6, _y));
    final labels = <_Label>[];
    if (legs.parks) {
      if (legs.driveMin > 0) RouteBrush.dots(canvas, const Offset(13, _y), Offset(driveEnd, _y));
      RouteBrush.pBox(canvas, Offset(pLeft + 12, _y));
      labels.addAll([
        _Label('운전 ${hm(legs.driveMin)}', hm(legs.driveMin), AppColors.sub, (6 + driveEnd) / 2, 1e6),
        _Label('주차 ${hm(legs.parkMin)}', hm(legs.parkMin), AppColors.brand, pLeft + 12, 1e6),
      ]);
    }
    final fixed = labels.length; // 짧게 줄이지 않는 앞쪽 글자 (운전·주차)

    final rides = legs.rides;
    if (rides.isEmpty) {
      RouteBrush.dots(canvas, Offset(tStart, _y), Offset(tEnd, _y));
    } else {
      final weights = [
        for (final (i, r) in rides.indexed)
          (r.walkBefore + r.waitMin + r.minutes + (i == rides.length - 1 ? legs.walkAfter : 0)).toDouble(),
      ];
      final sum = weights.fold(0.0, (a, b) => a + b);
      final starts = <double>[];
      var x = tStart;
      for (final (i, r) in rides.indexed) {
        final len = (tEnd - tStart) * (sum > 0 ? weights[i] / sum : 1 / rides.length);
        RouteBrush.solid(canvas, Offset(x, _y), Offset(x + len, _y), lineColor(r.kind, r.name, r.busType), 7);
        starts.add(x);
        labels.add(_Label(
            '${r.name} ${hm(r.rideMin)}', hm(r.rideMin), lineInk(r.kind, r.name, r.busType), x + len / 2, len));
        x += len;
      }
      for (final (i, r) in rides.indexed) {
        RouteBrush.ring(canvas, Offset(starts[i], _y), lineColor(r.kind, r.name, r.busType));
      }
    }
    RouteBrush.ring(canvas, Offset(tEnd, _y), AppColors.ink, r: 5.6, stroke: 3.4);
    if (labels.isNotEmpty) _paintLabels(canvas, w, labels, fixed);
  }

  void _paintLabels(Canvas canvas, double w, List<_Label> all, int fixed) {
    TextPainter tp(_Label l, bool compact) => TextPainter(
          text: TextSpan(text: compact ? l.compact : l.full, style: _labelStyle.copyWith(color: l.color)),
          textDirection: TextDirection.ltr,
          maxLines: 1,
        )..layout();

    var shown = [...all];
    for (var attempt = 0; attempt < all.length * 2 + 2; attempt++) {
      // 1) 전부 긴 글자 2) 노선만 짧게 3) 전부 짧게 4) 짧은 구간 글자부터 빼기
      final compactRides = attempt >= 1;
      final compactAll = attempt >= 2;
      final painters = [
        for (final (i, l) in shown.indexed) tp(l, compactAll || (compactRides && i >= fixed && all.length > 2)),
      ];
      final xs = _place([for (final p in painters) p.width], [for (final l in shown) l.center], w);
      if (xs != null) {
        for (final (i, p) in painters.indexed) {
          p.paint(canvas, Offset(xs[i], 28));
        }
        for (final p in painters) {
          p.dispose();
        }
        return;
      }
      for (final p in painters) {
        p.dispose();
      }
      if (attempt >= 2 && shown.length > 1) {
        final smallest = shown.reduce((a, b) => a.weight <= b.weight ? a : b);
        shown = [...shown]..remove(smallest);
      }
    }
  }

  /// 글자를 구간 가운데에 두되 겹치지 않게 밀어낸다. 폭이 모자라면 null.
  static List<double>? _place(List<double> widths, List<double> centers, double w, {double gap = 6}) {
    final xs = <double>[];
    var prevEnd = -gap;
    for (var i = 0; i < widths.length; i++) {
      final x = math.max(0.0, math.max(centers[i] - widths[i] / 2, prevEnd + gap));
      xs.add(x);
      prevEnd = x + widths[i];
    }
    var nextStart = w + gap;
    for (var i = widths.length - 1; i >= 0; i--) {
      xs[i] = math.min(xs[i], nextStart - gap - widths[i]);
      nextStart = xs[i];
    }
    return xs.isEmpty || xs.first >= 0 ? xs : null;
  }

  @override
  bool shouldRepaint(_StripPainter old) => old.legs != legs || old.scaleMin != scaleMin;
}

enum _Node { start, park, stop, end }

class _RailPainter extends CustomPainter {
  final _Node node;
  final Color color;
  final Color? solidBelow; // 노선 색 실선
  final bool dottedBelow; // 운전·도보 점선
  _RailPainter(this.node, {this.color = AppColors.ink, this.solidBelow, this.dottedBelow = false});

  @override
  void paint(Canvas canvas, Size size) {
    const x = 15.0;
    final top = node == _Node.park ? 23.0 : 19.0;
    if (solidBelow != null) RouteBrush.solid(canvas, Offset(x, top), Offset(x, size.height + 4), solidBelow!, 6);
    if (dottedBelow) RouteBrush.dots(canvas, Offset(x, top + 2), Offset(x, size.height), r: 1.5, step: 6);
    switch (node) {
      case _Node.start:
        canvas.drawCircle(const Offset(x, 10), 7, Paint()..color = AppColors.ink);
      case _Node.park:
        RouteBrush.pBox(canvas, const Offset(x, 9));
      case _Node.stop:
        RouteBrush.ring(canvas, const Offset(x, 10), color, r: 5, stroke: 4);
      case _Node.end:
        RouteBrush.ring(canvas, const Offset(x, 10), AppColors.ink, r: 5, stroke: 4);
    }
  }

  @override
  bool shouldRepaint(_RailPainter old) =>
      old.node != node || old.color != color || old.solidBelow != solidBelow || old.dottedBelow != dottedBelow;
}

class _RailRow extends StatelessWidget {
  final String time;
  final _RailPainter rail;
  final Widget title;
  final String? detail;
  final AppIcon? detailIcon;
  final Widget? extra;
  const _RailRow({
    required this.time,
    required this.rail,
    required this.title,
    this.detail,
    this.detailIcon,
    this.extra,
  });

  @override
  Widget build(BuildContext context) => IntrinsicHeight(
        child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          SizedBox(
            width: 46 * MediaQuery.textScalerOf(context).scale(13) / 13, // 큰 글자에서도 '08:00'이 한 줄에 들어가게
            child: Padding(
              padding: const EdgeInsets.only(top: 1),
              child: Text(time, style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w700, fontFeatures: tabular)),
            ),
          ),
          SizedBox(width: 30, child: CustomPaint(painter: rail)),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                DefaultTextStyle.merge(
                  style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700, height: 1.25),
                  child: title,
                ),
                if (detail != null)
                  Padding(
                    padding: const EdgeInsets.only(top: 3),
                    child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      if (detailIcon != null)
                        Padding(
                          padding: const EdgeInsets.only(right: 4, top: 1),
                          child: Ico(detailIcon!, size: 14, color: AppColors.sub),
                        ),
                      Expanded(
                        child: Text(keepAll(detail!),
                            style: const TextStyle(fontSize: 12.5, color: AppColors.sub, fontFeatures: tabular)),
                      ),
                    ]),
                  ),
                ?extra,
              ]),
            ),
          ),
        ]),
      );
}

/// 경로 상세의 세로 노선도: 왼쪽에 도착 시각, 가운데 선은 운전 점선 → 초록 P → 노선 색 실선.
/// 후보 역 경유(RouteRail.option)와 비교 기준(자가용으로 끝까지: 운전 → P → 도착, 대중교통만: 출발 → 노선 → 도착)이 같이 쓴다.
class RouteRail extends StatelessWidget {
  final RouteLegs legs;
  final DateTime departAt;
  final DateTime arriveAt;
  final String originLabel;
  final String destLabel;
  final DriveInfo? drive;
  final LotInfo? lot; // 주차하는 곳. 없으면 P 줄을 그리지 않는다 (대중교통만, 도착지 주차장을 모르는 자가용)
  final bool parkAtDest; // 자가용으로 끝까지: 주차장에서 도착지까지 걷는다
  final String spot; // 주차하고 걸어가는 곳: 역 · 정류장 · 터미널
  final String firstStart; // 첫 탑승 이름이 비었을 때 (주차한 역)
  final Widget? lotNote; // P 줄 아래 (고깔이 말풍선)
  const RouteRail({
    super.key,
    required this.legs,
    required this.departAt,
    required this.arriveAt,
    required this.originLabel,
    required this.destLabel,
    this.drive,
    this.lot,
    this.parkAtDest = false,
    this.spot = '역',
    this.firstStart = '',
    this.lotNote,
  });

  factory RouteRail.option(PlanOption o, {Key? key, required String originLabel, required String destLabel,
          Widget? lotNote}) =>
      RouteRail(
        key: key,
        legs: routeLegs(o),
        departAt: o.departAt,
        arriveAt: o.arriveAt,
        originLabel: originLabel,
        destLabel: destLabel,
        drive: o.drive,
        lot: o.lot,
        spot: o.station.spot,
        firstStart: o.station.name,
        lotNote: lotNote,
      );

  @override
  Widget build(BuildContext context) {
    final drive = this.drive;
    final lot = this.lot;
    final km = drive == null ? null : '${(drive.distanceM / 1000).toStringAsFixed(1)}km';
    final toll = drive == null || drive.toll <= 0 ? null : '통행료 ${won(drive.toll)}';
    final drives = lot != null || legs.driveMin > 0; // 도착지 주차장 정보가 없어도 운전은 한다
    // 차 없이 떠나면 첫 정류장·역까지 걷는 시간은 출발 줄에 적고, 그 정류장에는 닿는 시각을 적는다
    final firstWalk = drives || legs.rides.isEmpty ? 0 : legs.rides.first.walkBefore;
    var t = departAt.add(Duration(minutes: legs.driveMin + legs.parkMin));
    final rows = <Widget>[
      _RailRow(
        time: hhmm(departAt),
        rail: _RailPainter(_Node.start, dottedBelow: true),
        title: Text(originLabel, overflow: TextOverflow.ellipsis),
        detailIcon: drives ? AppIcon.car : firstWalk > 0 ? AppIcon.walk : null,
        detail: drives
            ? ['운전 ${hm(legs.driveMin)}', ?km, ?toll].join(' · ')
            : firstWalk > 0
                ? '도보 ${hm(firstWalk)}'
                : null,
      ),
      if (lot != null)
        _RailRow(
          time: hhmm(departAt.add(Duration(minutes: legs.driveMin))),
          rail: _RailPainter(_Node.park, dottedBelow: true),
          title: Text(lot.name),
          detailIcon: AppIcon.walk,
          detail: '주차·도보 ${legs.parkMin}분 · ${parkAtDest ? '도착지' : spot}까지 ${lot.walkM}m',
          extra: lotNote,
        ),
    ];
    for (final (i, r) in legs.rides.indexed) {
      final c = lineColor(r.kind, r.name, r.busType);
      final first = i == 0;
      final walk = first ? r.walkBefore - firstWalk : r.walkBefore; // 이 줄에 적을 도보
      t = r.startAt ?? t; // 서버가 준 시각이 있으면 반올림한 분을 더한 값보다 정확하다
      if (first) t = t.add(Duration(minutes: firstWalk));
      final wait = '${r.kind == 'bus' ? '버스' : r.kind == 'train' ? '기차' : '열차'} 대기 ${hm(r.waitMin)}';
      final detail = <String>[
        if (first && walk > 0) '도보 $walk분',
        if (!first) walk > 0 ? '환승 도보 $walk분' : '환승',
        if (r.waitMin > 0) wait,
        if (r.departAt != null) '${r.departAt} 출발',
        hm(r.minutes),
        if (r.end.isNotEmpty)
          r.arriveAt == null ? '${stopName(r, r.end)}까지' : '${stopName(r, r.end)} ${r.arriveAt} 도착',
      ];
      rows.add(_RailRow(
        time: hhmm(t),
        rail: _RailPainter(_Node.stop, color: c, solidBelow: c),
        title: Wrap(crossAxisAlignment: WrapCrossAlignment.center, runSpacing: 3, children: [
          Text(stopName(r, r.start.isNotEmpty ? r.start : (first ? firstStart : ''))),
          LineBadge(kind: r.kind, name: r.name, busType: r.busType),
        ]),
        detail: detail.join(' · '),
      ));
      t = t.add(Duration(minutes: walk + r.waitMin + r.minutes));
    }
    rows.add(_RailRow(
      time: hhmm(arriveAt),
      rail: _RailPainter(_Node.end),
      title: Text('$destLabel 도착', overflow: TextOverflow.ellipsis),
      detail: legs.walkAfter > 0 ? '내려서 도보 ${legs.walkAfter}분' : null,
    ));
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: rows);
  }
}

/// 역 이름 옆 노선 배지들
class LineBadges extends StatelessWidget {
  final RouteLegs legs;
  final List<String> fallback; // 구간 정보가 없으면 역의 노선
  final int max; // 화면 제목 옆은 좁아서 둘까지만 쓴다
  const LineBadges({super.key, required this.legs, this.fallback = const [], this.max = 3});

  @override
  Widget build(BuildContext context) {
    final lines = routeLines(legs);
    final shown = lines.isNotEmpty
        ? lines
        : [for (final n in fallback) (kind: n.startsWith('버스') ? 'bus' : 'subway', name: n, busType: '')];
    return Row(mainAxisSize: MainAxisSize.min, children: [
      for (final l in shown.take(max)) LineBadge(kind: l.kind, name: l.name, busType: l.busType),
    ]);
  }
}
