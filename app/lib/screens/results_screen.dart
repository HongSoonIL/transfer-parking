import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../advice.dart';
import '../api.dart';
import '../format.dart';
import '../models.dart';
import '../route_legs.dart';
import '../settings.dart';
import '../ui/gokkal.dart';
import '../ui/icons.dart';
import '../ui/kit.dart';
import '../ui/route_line.dart';
import '../ui/theme.dart';
import '../widgets/baseline_card.dart';
import 'baseline_screen.dart';
import 'detail_screen.dart';

/// F3 후보 비교 목록 · F4 비교 기준 · F5 정렬(빠른 순·저렴한 순).
/// 정렬마다 서버가 후보를 다시 고르므로(상위 5개) 정렬을 바꾸면 다시 요청하고, 결과는 정렬별로 기억한다.
/// 불러오는 중이거나 실패해도 정렬 알약은 그대로 둔다 (이미 받은 다른 정렬로 돌아갈 수 있게).
class ResultsScreen extends StatefulWidget {
  final AppSettings settings;
  final PlanQuery query;
  final ApiClient? api; // 테스트에서 바꿔 넣는다
  const ResultsScreen({super.key, required this.settings, required this.query, this.api});

  @override
  State<ResultsScreen> createState() => _ResultsScreenState();
}

class _ResultsScreenState extends State<ResultsScreen> {
  String _order = 'fast';
  final Map<String, PlanResult> _results = {};
  final Map<String, String> _errors = {};
  final Set<String> _loading = {}; // 지금 불러오는 정렬

  @override
  void initState() {
    super.initState();
    _load(_order);
  }

  Future<void> _load(String order) async {
    if (!_loading.add(order)) return;
    setState(() {
      _results.remove(order);
      _errors.remove(order);
    });
    try {
      final r = await (widget.api ?? ApiClient(widget.settings.apiBaseUrl)).plan(widget.query.withOrder(order));
      if (mounted) setState(() => _results[order] = r);
    } on ApiException catch (e) {
      if (mounted) setState(() => _errors[order] = e.message);
    } finally {
      _loading.remove(order);
      if (mounted) setState(() {});
    }
  }

  void _setOrder(String o) {
    setState(() => _order = o);
    if (!_results.containsKey(o)) _load(o);
  }

  @override
  Widget build(BuildContext context) {
    final q = widget.query;
    final r = _results[_order];
    final err = _errors[_order];
    final sort = _SortBar(
      order: _order,
      // 첫 검색이 끝나기 전에는 바꾸지 않는다 (같은 검색을 두 번 하게 된다)
      onChanged: _results.isEmpty && _loading.isNotEmpty ? null : _setOrder,
    );
    return Scaffold(
      appBar: AppBar(title: Text('${q.origin.name} → ${q.dest.name}', overflow: TextOverflow.ellipsis)),
      body: r != null
          ? ResultList(result: r, settings: widget.settings, sort: sort, onRetry: () => _load(_order))
          : Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              _WhenLine(departAt: q.departAt, returnAt: q.returnAt, stayMin: q.stayMin),
              sort,
              Expanded(child: err != null ? _Error(message: err, onRetry: () => _load(_order)) : const _Loading()),
            ]),
    );
  }
}

/// '내일 08:00 출발 · 3시간 30분 머무름 · 평일'
class _WhenLine extends StatelessWidget {
  final DateTime? departAt; // null이면 지금 출발
  final DateTime? returnAt;
  final int? stayMin;
  final String dayLabel;
  const _WhenLine({required this.departAt, required this.returnAt, required this.stayMin, this.dayLabel = ''});

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final back = returnAt;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 20),
      child: Text(
        [
          '${departAt == null ? '지금' : relativeDateTime(departAt!, now)} 출발',
          stayMin != null
              ? '${duration(stayMin!)} 머무름'
              : back == null
                  ? '귀가 예정 없음'
                  // 다른 날에 돌아오면 날짜도 적는다 (이틀 뒤 20:00을 그날 20:00으로 읽지 않게)
                  : '귀가 예정 ${DateUtils.isSameDay(back, departAt ?? now) ? hhmm(back) : relativeDateTime(back, now)}',
          if (dayLabel.isNotEmpty) dayLabel,
        ].join(' · '),
        style: const TextStyle(color: AppColors.sub, fontSize: 13, fontFeatures: tabular),
      ),
    );
  }
}

/// 빠른 순 · 저렴한 순 (알약 두 개)
class _SortBar extends StatelessWidget {
  final String order;
  final ValueChanged<String>? onChanged;
  const _SortBar({required this.order, required this.onChanged});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
        child: Row(children: [
          for (final (value, label, icon) in [
            ('fast', '빠른 순', AppIcon.bolt),
            ('cheap', '저렴한 순', AppIcon.won),
          ])
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: _SortPill(
                label: label,
                icon: icon,
                on: order == value,
                onTap: onChanged == null || order == value ? null : () => onChanged!(value),
              ),
            ),
        ]),
      );
}

class _SortPill extends StatelessWidget {
  final String label;
  final AppIcon icon;
  final bool on;
  final VoidCallback? onTap;
  const _SortPill({required this.label, required this.icon, required this.on, this.onTap});

  @override
  Widget build(BuildContext context) {
    final fg = on ? Colors.white : AppColors.sub;
    return Semantics(
      button: true,
      selected: on,
      child: Material(
        color: on ? AppColors.ink : Colors.white,
        shape: const StadiumBorder(),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Container(
            height: 38,
            padding: const EdgeInsets.symmetric(horizontal: 16),
            alignment: Alignment.center,
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Ico(icon, size: 16, color: fg),
              const SizedBox(width: 5),
              Text(label, style: jua(15.5, color: fg)),
            ]),
          ),
        ),
      ),
    );
  }
}

class _Loading extends StatelessWidget {
  const _Loading();
  @override
  Widget build(BuildContext context) => Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Gokkal(size: 88),
            const SizedBox(height: 14),
            const SizedBox(width: 120, child: LinearProgressIndicator(minHeight: 5, borderRadius: BorderRadius.all(Radius.circular(3)))),
            const SizedBox(height: 18),
            Text(keepAll('갈아탈 곳마다 운전·대중교통 시간을 계산하고 있어요.\n처음 가는 길은 30초쯤 걸릴 수 있어요.'),
                textAlign: TextAlign.center, style: const TextStyle(color: AppColors.sub, height: 1.5)),
          ]),
        ),
      );
}

class _Error extends StatelessWidget {
  final String message;
  final VoidCallback onRetry;
  const _Error({required this.message, required this.onRetry});
  @override
  Widget build(BuildContext context) => Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Gokkal(mood: GokkalMood.worried, size: 88),
            const SizedBox(height: 14),
            Text(keepAll(message), textAlign: TextAlign.center, style: const TextStyle(fontSize: 15, height: 1.5)),
            const SizedBox(height: 18),
            SizedBox(width: 160, child: SecondaryButton(label: '다시 시도', onPressed: onRetry)),
          ]),
        ),
      );
}

class ResultList extends StatelessWidget {
  final PlanResult result;
  final AppSettings settings;
  final Widget? sort; // 정렬 알약 (결과 화면에서 넣는다)
  final VoidCallback? onRetry; // 환승 경로를 계산하지 못했을 때 '다시 찾아보기'
  const ResultList({super.key, required this.result, required this.settings, this.sort, this.onRetry});

  void _openBaseline(BuildContext context, BaselineInfo b) => Navigator.of(context).push(MaterialPageRoute(
        builder: (_) => BaselineScreen(baseline: b, route: b.route!, result: result),
      ));

  /// 경로를 계산하지 못한 비교 기준은 누를 수 없다
  VoidCallback? _tap(BuildContext context, BaselineInfo b) =>
      b.ok && b.route != null ? () => _openBaseline(context, b) : null;

  @override
  Widget build(BuildContext context) {
    final r = result;
    final drive = baselineOf(r, 'drive_through');
    final advice = Advice.of(r);
    final first = advice.first; // 1순위로 올린 '대중교통만'
    final legs = {for (final o in r.options) o: routeLegs(o)};
    // 카드끼리 같은 눈금: 가장 오래 걸리는 경로가 띠 끝까지 닿는다
    final cards = r.options.isEmpty ? r.baselines : [?first];
    final scale = [
      ...legs.values,
      for (final b in cards)
        if (b.route != null) baselineLegs(b.route!),
    ].fold(1, (m, l) => math.max(m, l.spanMin));
    const muted = TextStyle(color: AppColors.sub, fontSize: 12.5, height: 1.45);
    // 환승 경로가 하나도 없으면 조회 한도 이야기는 고깔이가 크게 한다 (같은 말을 두 번 하지 않는다)
    final notices = r.options.isEmpty && r.quotaExceeded
        ? r.notices.where((n) => !n.contains('한도를 다 썼어요'))
        : r.notices;
    return ListView(
      padding: const EdgeInsets.only(bottom: 28),
      children: [
        _WhenLine(
            departAt: r.departNow ? null : r.departAt, returnAt: r.returnAt, stayMin: r.stayMin, dayLabel: r.dayLabel),
        ?sort,
        for (final n in notices)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
            child: InfoRow(
              icon: AppIcon.info,
              // 빨강은 한도에 걸려 덜 찾은 경우만. 유가 어림·고속버스 제외는 오류처럼 보이지 않게 한다
              bg: r.quotaExceeded ? AppColors.crowdedSoft : AppColors.tip,
              fg: r.quotaExceeded ? AppColors.crowded : AppColors.ink,
              text: Text(keepAll(n), maxLines: 5),
            ),
          ),
        if (r.options.isEmpty)
          ..._noOptions(context, scale)
        else ...[
          if (advice.notes.isNotEmpty)
            _AdviceTalk(
              notes: advice.notes,
              // 바로 아래 1순위 카드가 있으면 경로 보기를 또 두지 않는다
              onOpen: (b) => identical(b, first) ? null : _tap(context, b),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
            child: IntrinsicHeight(
              child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                for (final (i, b) in r.baselines.indexed) ...[
                  if (i > 0) const SizedBox(width: 8),
                  Expanded(child: _BaselineBox(b, onTap: _tap(context, b))),
                ],
              ]),
            ),
          ),
        ],
        if (first != null) BaselineCard(baseline: first, rank: 1, scaleMin: scale, onTap: _tap(context, first)),
        for (final o in r.options)
          _OptionCard(
            option: o,
            rank: o.rank + (first == null ? 0 : 1),
            legs: legs[o]!,
            scaleMin: scale,
            drive: drive,
            onTap: () => Navigator.of(context).push(MaterialPageRoute(
              builder: (_) => DetailScreen(option: o, result: r, settings: settings),
            )),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(22, 14, 22, 0),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            if (r.dominated.isNotEmpty)
              Text(keepAll('끝까지 운전하는 것보다 비싸고 별로 빠르지 않아 뺀 곳: ${r.dominated.map(placeLabel).join(', ')}'), style: muted),
            if (r.noRide.isNotEmpty) Text(keepAll('막차가 끊겨 뺀 곳: ${r.noRide.map(placeLabel).join(', ')}'), style: muted),
            for (final s in r.skipped) Text('계산하지 못한 곳: $s', style: muted),
            Text(r.fuelText, style: muted),
          ]),
        ),
      ],
    );
  }

  /// 보여줄 환승 경로가 없을 때: 까닭과, 그래도 갈 수 있는 두 경로를 큰 카드로 (F3)
  List<Widget> _noOptions(BuildContext context, int scale) {
    final r = result;
    final why = whyNoOptions(r);
    final byOrder = [...r.baselines]..sort((a, b) => _sortKey(a).compareTo(_sortKey(b)));
    final found = r.baselines.where((b) => b.ok && b.totalMin != null).toList();
    return [
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 4),
        child: GokkalTalk(
          gokkal: Gokkal(mood: found.isEmpty ? GokkalMood.worried : GokkalMood.happy, size: 72),
          bubble: Bubble(
            radius: 24,
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(keepAll(why.title), style: jua(21, height: 1.25)),
              const SizedBox(height: 5),
              Text(keepAll(why.body), style: const TextStyle(fontSize: 14, color: AppColors.sub, height: 1.45)),
            ]),
          ),
        ),
      ),
      for (final b in byOrder)
        BaselineCard(
          baseline: b,
          scaleMin: scale,
          wins: winsOver(b, found.where((o) => o.kind != b.kind).firstOrNull),
          onTap: _tap(context, b),
        ),
      // 잠깐의 길찾기 오류일 수 있으면 다시 찾을 수 있게 한다
      if (onRetry != null && !r.quotaExceeded && (found.isEmpty || r.skipped.isNotEmpty))
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 14, 16, 0),
          child: SecondaryButton(label: '다시 찾아보기', onPressed: onRetry),
        ),
    ];
  }

  /// 고른 정렬(빠른 순·저렴한 순)에서 작은 쪽이 먼저. 모르는 값은 뒤로.
  num _sortKey(BaselineInfo b) {
    if (!b.ok || b.totalMin == null) return double.infinity;
    if (result.order != 'cheap') return b.totalMin!;
    return b.costComplete && b.cost != null ? b.cost! : double.maxFinite;
  }
}

/// 환승하지 않는 쪽이 나을 때 고깔이가 맨 위에서 알려준다 (F4)
class _AdviceTalk extends StatelessWidget {
  final List<AdviceNote> notes;
  final VoidCallback? Function(BaselineInfo) onOpen;
  const _AdviceTalk({required this.notes, required this.onOpen});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 14, 16, 4),
        child: GokkalTalk(
          gokkal: const Gokkal(mood: GokkalMood.happy, size: 60),
          bubble: Bubble(
            color: AppColors.tip,
            radius: 22,
            padding: const EdgeInsets.symmetric(horizontal: 15, vertical: 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              for (final (i, n) in notes.indexed) ...[
                if (i > 0) const Padding(padding: EdgeInsets.symmetric(vertical: 10), child: DashedDivider()),
                Text(keepAll(n.title), style: jua(18.5, height: 1.25)),
                const SizedBox(height: 4),
                Text(keepAll(n.body), style: const TextStyle(fontSize: 13.5, height: 1.45, fontFeatures: tabular)),
                if (onOpen(n.target) case final open?)
                  InkWell(
                    onTap: open,
                    borderRadius: BorderRadius.circular(10),
                    child: Padding(
                      padding: const EdgeInsets.only(top: 8, bottom: 4),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        Text(n.target.kind == 'drive_through' ? '자가용 경로 보기' : '대중교통 경로 보기',
                            style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: AppColors.brand)),
                        const SizedBox(width: 2),
                        const Ico(AppIcon.chevronRight, size: 15, color: AppColors.brand),
                      ]),
                    ),
                  ),
              ],
            ]),
          ),
        ),
      );
}

/// 비교 기준 칸 (자가용으로 끝까지 · 대중교통만). 누르면 경로 상세 (BaselineScreen).
class _BaselineBox extends StatelessWidget {
  final BaselineInfo b;
  final VoidCallback? onTap;
  const _BaselineBox(this.b, {this.onTap});

  @override
  Widget build(BuildContext context) {
    final known = b.cost == null ? '' : costText(b.cost, complete: b.costComplete);
    final cost = b.cost == null || b.cost == 0 || b.costComplete ? known : '$known 이상';
    final body = Padding(
      padding: const EdgeInsets.fromLTRB(13, 9, 9, 9),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Ico(b.kind == 'drive_through' ? AppIcon.car : AppIcon.transit, size: 14, color: AppColors.sub),
          const SizedBox(width: 4),
          Expanded(
            // 좁은 화면에서 글자를 크게 써도 '자가용으로 끝…'으로 잘리지 않게 줄여서 다 보인다
            child: FittedBox(
              fit: BoxFit.scaleDown,
              alignment: Alignment.centerLeft,
              child: Text(b.label,
                  maxLines: 1,
                  style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.sub)),
            ),
          ),
          if (onTap != null) const Ico(AppIcon.chevronRight, size: 14, color: AppColors.faint),
        ]),
        const SizedBox(height: 2),
        if (!b.ok)
          Text(b.noRide ? '막차가 끊겼어요' : '계산하지 못했어요',
              style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600, color: AppColors.sub))
        else
          Text.rich(
            TextSpan(children: [
              TextSpan(text: hm(b.totalMin)),
              if (cost.isNotEmpty)
                TextSpan(
                  text: '  $cost',
                  style: const TextStyle(fontSize: 13, fontWeight: FontWeight.w500, color: AppColors.sub),
                ),
            ]),
            style: const TextStyle(fontSize: 14.5, fontWeight: FontWeight.w700, fontFeatures: tabular),
          ),
      ]),
    );
    return Semantics(
      button: onTap != null,
      label: onTap == null ? null : '${b.label} 경로 보기',
      child: Material(
        color: AppColors.tint,
        borderRadius: BorderRadius.circular(18),
        clipBehavior: Clip.antiAlias,
        child: InkWell(onTap: onTap, child: body),
      ),
    );
  }
}

/// 자가용으로 끝까지와 견준 말: '자가용보다 ' + '20분 빠르고 8,600원 저렴해요'
({String lead, String gist})? compareParts(PlanOption o, BaselineInfo? d) {
  if (d == null || !d.ok || d.totalMin == null) return null;
  final parts = <(String, String)>[]; // (이어 쓰는 꼴, 끝맺는 꼴)
  final dt = d.totalMin! - o.totalMin;
  if (dt.abs() >= 3) parts.add(dt > 0 ? ('${hm(dt)} 빠르고', '${hm(dt)} 빨라요') : ('${hm(-dt)} 느리고', '${hm(-dt)} 느려요'));
  if (d.cost != null && d.costComplete && o.cost.complete) {
    final dc = d.cost! - o.cost.total;
    if (dc.abs() >= 500) {
      parts.add(dc > 0 ? ('${won(dc)} 저렴하고', '${won(dc)} 저렴해요') : ('${won(-dc)} 비싸고', '${won(-dc)} 비싸요'));
    }
  }
  if (parts.isEmpty) return (lead: '자가용과 ', gist: '비슷해요');
  final gist = [for (final (i, p) in parts.indexed) i == parts.length - 1 ? p.$2 : p.$1].join(' ');
  return (lead: '자가용보다 ', gist: gist);
}

/// '자가용보다 12분 빠르고 3,000원 저렴해요'
String? compareToDrive(PlanOption o, BaselineInfo? d) {
  final c = compareParts(o, d);
  return c == null ? null : '${c.lead}${c.gist}';
}

class _OptionCard extends StatelessWidget {
  final PlanOption option;
  final int rank; // 화면 순위. '대중교통만'이 1순위면 서버 순위(option.rank)보다 하나 뒤다
  final RouteLegs legs;
  final int scaleMin;
  final BaselineInfo? drive;
  final VoidCallback onTap;
  const _OptionCard({
    required this.option,
    required this.rank,
    required this.legs,
    required this.scaleMin,
    required this.drive,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final o = option;
    final cmp = compareParts(o, drive);
    final b = o.planB;
    final d = o.deadline;
    return AppCard(
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        // 좁은 화면이나 큰 글자에서는 노선 배지가 다음 줄로 내려간다
        SizedBox(
          width: double.infinity,
          child: Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8,
            runSpacing: 6,
            children: [
              Row(mainAxisSize: MainAxisSize.min, children: [
                RankDisc(rank),
                const SizedBox(width: 8),
                Flexible(
                  child: Text('${o.station.label} 경유', maxLines: 1, overflow: TextOverflow.ellipsis, style: jua(19)),
                ),
              ]),
              LineBadges(legs: legs, fallback: o.station.lines),
            ],
          ),
        ),
        const SizedBox(height: 10),
        TimeAndCost(totalMin: o.totalMin, cost: won(o.cost.total), note: o.cost.missingLabel),
        if (cmp != null)
          Padding(
            padding: const EdgeInsets.only(top: 8, bottom: 2),
            child: Bubble(
              color: AppColors.mint,
              tail: TailSide.bottom,
              tailOffset: 26,
              radius: 14,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
              child: Text.rich(
                TextSpan(children: [
                  TextSpan(text: keepAll(cmp.lead)),
                  TextSpan(text: keepAll(cmp.gist), style: const TextStyle(fontWeight: FontWeight.w700)),
                ]),
                style: const TextStyle(fontSize: 13, fontFeatures: tabular),
              ),
            ),
          ),
        const SizedBox(height: 14),
        RouteStrip(legs: legs, scaleMin: scaleMin),
        Padding(
          padding: const EdgeInsets.only(top: 7),
          child: Text(
            keepAll(
                '${hhmm(o.departAt)} 출발 → ${hhmm(o.arriveAt)} 도착 · 주차장에서 ${o.station.spot}까지 도보 ${o.lot.walkMin.round()}분'),
            style: const TextStyle(fontSize: 12.5, color: AppColors.sub, fontFeatures: tabular),
          ),
        ),
        const SizedBox(height: 4),
        if (o.parkingStatus != null) InfoRow.status(o.parkingStatus!),
        InfoRow(
          icon: AppIcon.planB,
          text: Text(b == null ? '플랜 B를 계산하지 못했어요' : '플랜 B · ${keepAll(b.label)}', maxLines: 3),
          em: b == null ? null : extraMin(b.extraMin),
        ),
        if (d?.leaveBy != null)
          DeadlineRow(d!, arriveAt: o.arriveAt)
        else
          InfoRow(
            icon: AppIcon.moon,
            text: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text('귀가 마감을 계산하지 못했어요'),
              // '버스 막차 시각은 알 수 없어요. 돌아오는 막차를 꼭 확인하세요'
              for (final n in d?.notes ?? const <String>[])
                Text(keepAll(n), maxLines: 3, style: const TextStyle(fontSize: 12.5, color: AppColors.sub)),
            ]),
          ),
        for (final w in o.warnings) WarningRow(w),
      ]),
    );
  }
}
