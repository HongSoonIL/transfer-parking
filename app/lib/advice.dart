/// 환승하지 않는 쪽이 나을 때의 안내 (F3·F4, PRD 계산 로직 4). 서버가 준 분·원만 비교하는 순수 함수다.
library;

import 'format.dart';
import 'models.dart';

/// 결과 맨 위의 안내 하나. target은 누르면 보여줄 경로.
class AdviceNote {
  final String title;
  final String body;
  final BaselineInfo target;
  const AdviceNote(this.title, this.body, this.target);
}

class Advice {
  final BaselineInfo? first; // 1순위 카드로 올릴 '대중교통만'. 올리지 않으면 null (환승 경로가 그대로 1순위)
  final List<AdviceNote> notes;
  const Advice({this.first, this.notes = const []});

  factory Advice.of(PlanResult r) {
    if (r.options.isEmpty) return const Advice(); // 이때는 두 경로를 큰 카드로 보여준다 (whyNoOptions)
    final drive = baselineOf(r, 'drive_through'), transit = baselineOf(r, 'transit_only');
    final transitNote = transit == null ? null : _transitFaster(transit, r.options, drive);
    final driveNote = drive == null ? null : _driveCheaper(drive, r.options);
    // 대중교통만이 더 빠르고 자가용보다 싸기까지 하면 자가용 이야기는 하지 않는다
    final showDrive = driveNote != null &&
        (transitNote == null || !transit!.costComplete || drive!.cost! < transit.cost!);
    return Advice(
      // 저렴한 순에서는 요금도 가장 쌀 때만 1순위로 올린다
      first: transitNote != null && (r.order != 'cheap' || _cheapest(transit!, r.options)) ? transit : null,
      notes: [?transitNote, if (showDrive) driveNote],
    );
  }
}

/// 비교 기준 (kind: drive_through | transit_only). 계산하지 못했으면 null.
BaselineInfo? baselineOf(PlanResult r, String kind) =>
    r.baselines.where((b) => b.kind == kind && b.ok && b.totalMin != null).firstOrNull;

/// 빠른 순에서 앞에 오는지 (서버 engine/ranking.sort_key와 같은 순서): 시간이 짧은 쪽, 같으면 비용이 낮은 쪽.
bool _ahead(BaselineInfo b, PlanOption o) =>
    b.totalMin! < o.totalMin || (b.totalMin == o.totalMin && b.costComplete && b.cost! <= o.cost.total);

/// 요금을 다 모르는 경로의 합계는 실제보다 작으므로, 그것보다도 싸면 확실히 싸다.
bool _cheapest(BaselineInfo b, List<PlanOption> options) =>
    b.costComplete && options.every((o) => b.cost! <= o.cost.total);

AdviceNote? _transitFaster(BaselineInfo b, List<PlanOption> options, BaselineInfo? drive) {
  if (!options.every((o) => _ahead(b, o))) return null;
  final best = options.reduce((x, y) => x.totalMin <= y.totalMin ? x : y);
  final min = best.totalMin - b.totalMin!;
  final name = '가장 빠른 환승 경로(${best.station.label})';
  final wait = _busWaitLeftOut(b) ? ' 다만 버스를 기다리는 시간은 빠져 있어요.' : '';
  // 운전이 그보다도 빠르면 대중교통만이 가장 빠른 것처럼 들리지 않게 세 경로의 시간을 나란히 적는다
  if (min > 0 && drive != null && b.totalMin! - drive.totalMin! >= 3) {
    return AdviceNote(
        '이번에는 갈아타지 않는 게 더 빨라요',
        '자가용으로 끝까지 가면 ${hm(drive.totalMin!)}, 대중교통만 이용하면 ${hm(b.totalMin!)} 걸려요. '
            '$name는 ${hm(best.totalMin)}이에요.$wait',
        b);
  }
  final cost = b.costComplete && best.cost.complete ? best.cost.total - b.cost! : null;
  final saved = switch (cost) {
    null => null,
    >= 500 => '왕복 ${won(cost)} 덜 들어요',
    <= -500 => '왕복 ${won(-cost)} 더 들어요',
    _ => '비용은 비슷해요',
  };
  final body = min == 0
      ? (saved == null ? '$name와 걸리는 시간이 같아요.' : '$name와 걸리는 시간이 같고 $saved.')
      : (saved == null ? '$name보다 ${hm(min)} 빨라요.' : '$name보다 ${hm(min)} 빠르고 $saved.');
  return AdviceNote(
      min == 0 ? '차 없이 대중교통만 이용해도 걸리는 시간이 같아요' : '차 없이 대중교통만 이용하는 게 더 빨라요', '$body$wait', b);
}

/// 시내·마을버스는 배차 간격을 몰라 서버가 대기를 더하지 않는다.
bool _busWaitLeftOut(BaselineInfo b) =>
    b.route?.transit?.steps.any((s) => s.kind == 'bus' && (s.waitMin ?? 0) == 0) ?? false;

AdviceNote? _driveCheaper(BaselineInfo b, List<PlanOption> options) {
  if (!b.costComplete || b.cost == null) return null;
  final best = options.reduce((x, y) => x.cost.total <= y.cost.total ? x : y);
  final saved = best.cost.total - b.cost!;
  if (saved < 500) return null; // 이만큼은 비슷하다고 본다 (결과 카드의 '자가용과 비슷해요'와 같은 기준)
  final min = b.totalMin! - best.totalMin;
  final time = min >= 3
      ? '대신 ${hm(min)} 더 걸려요.'
      : min <= -3
          ? '시간도 ${hm(-min)} 덜 걸려요.'
          : '걸리는 시간은 비슷해요.';
  final more = best.cost.complete ? '' : ' 넘게'; // 그 경로는 빠진 요금이 더 있다
  return AdviceNote('자가용으로 끝까지 가는 게 더 경제적이에요',
      '가장 저렴한 환승 경로(${best.station.label})보다 왕복 ${won(saved)}$more 덜 들어요. $time', b);
}

/// 보여줄 환승 경로가 없을 때 그 까닭과, 대신 갈 수 있는 경로가 있다는 말
({String title, String body}) whyNoOptions(PlanResult r) {
  final found = r.baselines.where((b) => b.ok && b.totalMin != null).length;
  final go = switch (found) { 0 => '', 1 => ' 이 경로로 갈 수 있어요.', _ => ' 아래 두 경로 중에서 골라 보세요.' };
  if (r.quotaExceeded) {
    return (title: '오늘은 환승 경로를 더 찾을 수 없어요', body: '대중교통 조회 한도를 다 썼어요. 내일 다시 찾아 주세요.$go');
  }
  if (r.noRide.length > r.dominated.length) {
    return (
      title: '${r.departNow ? '지금은' : '그 시각에는'} 막차가 끊겨 갈아탈 수 없어요',
      body: '역에 주차해도 탈 전철이 없는 시간이에요.$go 아침 5시 30분 뒤에 출발하면 갈아타는 경로도 찾을 수 있어요.',
    );
  }
  if (r.dominated.isNotEmpty) {
    return (
      title: '이번에는 갈아타지 않는 게 나아요',
      body: '${someOf(r.dominated)}에서 갈아타면 끝까지 운전하는 것보다 비싸고 시간도 별로 줄지 않아요.$go',
    );
  }
  if (r.skipped.isNotEmpty) {
    return (title: '환승 경로를 계산하지 못했어요', body: '갈아탈 곳은 있지만 길찾기 결과를 받지 못했어요. 잠시 뒤 다시 찾아보세요.$go');
  }
  return (title: '근처에 갈아탈 만한 곳이 없어요', body: '가는 길에 주차장이 있는 역이나 정류장을 찾지 못했어요.$go');
}

/// '탄현역·일산역·대곡역 등 5곳'
String someOf(List<String> names, [int max = 3]) =>
    names.length <= max ? names.join('·') : '${names.take(max).join('·')} 등 ${names.length}곳';

/// 두 비교 기준 카드에 붙일 표시. 차이가 작으면(3분·500원 미만) 붙이지 않는다.
List<String> winsOver(BaselineInfo b, BaselineInfo? other) => [
      if (other?.totalMin != null && b.totalMin != null && other!.totalMin! - b.totalMin! >= 3) '더 빨라요',
      if (other != null && b.costComplete && b.cost != null && other.cost != null && other.cost! - b.cost! >= 500)
        '더 저렴해요',
    ];
