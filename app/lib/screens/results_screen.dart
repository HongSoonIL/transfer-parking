import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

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
import 'baseline_screen.dart';
import 'detail_screen.dart';

/// F3 후보 역 비교 목록 · F4 비교 기준 · F5 정렬(빠른 순·저렴한 순).
/// 정렬마다 서버가 후보를 다시 고르므로(상위 5개) 정렬을 바꾸면 다시 요청하고, 결과는 정렬별로 기억한다.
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
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final order = _order;
    setState(() {
      _loading = true;
      _errors.remove(order);
    });
    try {
      final r = await (widget.api ?? ApiClient(widget.settings.apiBaseUrl)).plan(widget.query.withOrder(order));
      if (mounted) setState(() => _results[order] = r);
    } on ApiException catch (e) {
      if (mounted) setState(() => _errors[order] = e.message);
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  void _setOrder(String o) {
    setState(() => _order = o);
    if (!_results.containsKey(o)) _load();
  }

  @override
  Widget build(BuildContext context) {
    final q = widget.query;
    final r = _results[_order];
    final err = _errors[_order];
    return Scaffold(
      appBar: AppBar(title: Text('${q.origin.name} → ${q.dest.name}', overflow: TextOverflow.ellipsis)),
      body: _loading && r == null
          ? const _Loading()
          : err != null && r == null
              ? _Error(message: err, onRetry: _load)
              : r == null
                  ? const SizedBox.shrink()
                  : ResultList(
                      result: r,
                      settings: widget.settings,
                      sort: _SortBar(order: _order, onChanged: _loading ? null : _setOrder),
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
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Gokkal(size: 88),
            const SizedBox(height: 14),
            const SizedBox(width: 120, child: LinearProgressIndicator(minHeight: 5, borderRadius: BorderRadius.all(Radius.circular(3)))),
            const SizedBox(height: 18),
            Text(keepAll('후보 역마다 운전·대중교통 시간을 계산하고 있어요.\n처음 가는 길은 30초쯤 걸릴 수 있어요.'),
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
        child: Padding(
          padding: const EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const Gokkal(mood: GokkalMood.worried, size: 88),
            const SizedBox(height: 14),
            Text(message, textAlign: TextAlign.center, style: const TextStyle(fontSize: 15, height: 1.5)),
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
  const ResultList({super.key, required this.result, required this.settings, this.sort});

  @override
  Widget build(BuildContext context) {
    final r = result;
    final drive = r.baselines.where((b) => b.kind == 'drive_through').firstOrNull;
    final ret = r.stayMin != null
        ? '${duration(r.stayMin!)} 머무름'
        : r.returnAt == null
            ? '귀가 예정 없음'
            : '귀가 예정 ${hhmm(r.returnAt)}';
    final legs = {for (final o in r.options) o: routeLegs(o)};
    // 후보끼리 같은 눈금: 가장 오래 걸리는 후보가 띠 끝까지 닿는다
    final scale = legs.values.fold(1, (m, l) => math.max(m, l.spanMin));
    const muted = TextStyle(color: AppColors.sub, fontSize: 12.5, height: 1.45);
    return ListView(
      padding: const EdgeInsets.only(bottom: 28),
      children: [
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: 20),
          child: Text('${r.departNow ? '지금' : relativeDateTime(r.departAt, DateTime.now())} 출발 · $ret · ${r.dayLabel}',
              style: const TextStyle(color: AppColors.sub, fontSize: 13, fontFeatures: tabular)),
        ),
        ?sort,
        for (final n in r.notices)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16),
            child: InfoRow(
              icon: AppIcon.info,
              bg: AppColors.crowdedSoft,
              fg: AppColors.crowded,
              text: Text(n, maxLines: 3),
            ),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
          child: IntrinsicHeight(
            child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              for (final (i, b) in r.baselines.indexed) ...[
                if (i > 0) const SizedBox(width: 8),
                Expanded(
                  child: _BaselineBox(
                    b,
                    onTap: b.ok && b.route != null
                        ? () => Navigator.of(context).push(MaterialPageRoute(
                              builder: (_) => BaselineScreen(baseline: b, route: b.route!, result: r),
                            ))
                        : null,
                  ),
                ),
              ],
            ]),
          ),
        ),
        if (r.options.isEmpty)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 22, 16, 0),
            child: GokkalTalk(
              gokkal: const Gokkal(mood: GokkalMood.worried, size: 56),
              bubble: Bubble(
                child: Text(keepAll(r.quotaExceeded
                    ? '대중교통 조회 한도 때문에 후보 역을 계산하지 못했어요. 내일 다시 찾아 주세요.'
                    : '조건에 맞는 후보 역이 없어요. 위의 비교 기준으로 가는 게 나아요.')),
              ),
            ),
          ),
        for (final o in r.options)
          _OptionCard(
            option: o,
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
              Text(keepAll('자가용으로 끝까지보다 비싼데 별로 빠르지 않거나 거의 다 운전해 가서 뺀 역: ${r.dominated.join(', ')}'), style: muted),
            for (final s in r.skipped) Text('계산하지 못한 역: $s', style: muted),
            Text(r.fuelText, style: muted),
          ]),
        ),
      ],
    );
  }
}

/// 비교 기준 칸 (자가용으로 끝까지 · 대중교통만). 누르면 경로 상세 (BaselineScreen).
class _BaselineBox extends StatelessWidget {
  final BaselineInfo b;
  final VoidCallback? onTap;
  const _BaselineBox(this.b, {this.onTap});

  @override
  Widget build(BuildContext context) {
    final cost = b.cost == null ? '' : '${won(b.cost)}${b.costComplete ? '' : ' 이상'}';
    final body = Padding(
      padding: const EdgeInsets.fromLTRB(13, 9, 9, 9),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          Ico(b.kind == 'drive_through' ? AppIcon.car : AppIcon.transit, size: 14, color: AppColors.sub),
          const SizedBox(width: 4),
          Expanded(
            child: Text(b.label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.sub)),
          ),
          if (onTap != null) const Ico(AppIcon.chevronRight, size: 14, color: AppColors.faint),
        ]),
        const SizedBox(height: 2),
        if (!b.ok)
          const Text('계산하지 못했어요', style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600, color: AppColors.sub))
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
  if (dt.abs() >= 3) parts.add(dt > 0 ? ('$dt분 빠르고', '$dt분 빨라요') : ('${-dt}분 느리고', '${-dt}분 느려요'));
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
  final RouteLegs legs;
  final int scaleMin;
  final BaselineInfo? drive;
  final VoidCallback onTap;
  const _OptionCard({
    required this.option,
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
    final first = o.rank == 1;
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
                Container(
                  width: 26,
                  height: 26,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(color: first ? AppColors.cone : AppColors.tint, shape: BoxShape.circle),
                  child: Text('${o.rank}', style: jua(15, color: first ? Colors.white : AppColors.ink, height: 1.1)),
                ),
                const SizedBox(width: 8),
                Flexible(
                  child: Text('${o.station.name}역 경유', maxLines: 1, overflow: TextOverflow.ellipsis, style: jua(19)),
                ),
              ]),
              LineBadges(legs: legs, fallback: o.station.lines),
            ],
          ),
        ),
        const SizedBox(height: 10),
        Row(children: [
          Expanded(child: _BigNumber(label: '총 걸리는 시간', value: hm(o.totalMin))),
          Expanded(
            child: _BigNumber(
              label: '왕복 비용',
              value: won(o.cost.total),
              note: o.cost.complete ? null : '+ 주차비 미상',
            ),
          ),
        ]),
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
                  TextSpan(text: cmp.lead),
                  TextSpan(text: cmp.gist, style: const TextStyle(fontWeight: FontWeight.w700)),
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
            '${hhmm(o.departAt)} 출발 → ${hhmm(o.arriveAt)} 도착 · 주차장에서 역까지 도보 ${o.lot.walkMin.round()}분',
            style: const TextStyle(fontSize: 12.5, color: AppColors.sub, fontFeatures: tabular),
          ),
        ),
        const SizedBox(height: 4),
        if (o.parkingStatus != null) InfoRow.status(o.parkingStatus!),
        InfoRow(
          icon: AppIcon.planB,
          text: Text(b == null ? '플랜 B를 계산하지 못했어요' : '플랜 B · ${b.label}'),
          em: b == null ? null : extraMin(b.extraMin),
        ),
        InfoRow(
          icon: AppIcon.moon,
          text: d?.leaveBy == null
              ? const Text('귀가 마감을 계산하지 못했어요')
              : Text.rich(TextSpan(children: [
                  const TextSpan(text: '귀가 · '),
                  TextSpan(
                      text: hhmm(d!.leaveBy),
                      style: const TextStyle(fontWeight: FontWeight.w700, fontFeatures: tabular)),
                  const TextSpan(text: '까지 출발하세요'),
                ])),
          em: d?.leaveBy == null ? null : (d!.limitedBy == 'last_train' ? '막차 기준' : '주차장 종료 기준'),
        ),
        for (final w in o.warnings)
          InfoRow(icon: AppIcon.warning, bg: AppColors.coneSoft, fg: AppColors.caution, text: Text(w)),
      ]),
    );
  }
}

/// '총 걸리는 시간 / 1시간 12분' 같은 큰 숫자 한 칸
class _BigNumber extends StatelessWidget {
  final String label;
  final String value;
  final String? note;
  const _BigNumber({required this.label, required this.value, this.note});

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.faint)),
        FittedBox(
          fit: BoxFit.scaleDown,
          alignment: Alignment.centerLeft,
          child: Text(value, style: jua(28, height: 1.15)),
        ),
        if (note != null) Text(note!, style: const TextStyle(fontSize: 11.5, color: AppColors.sub)),
      ]);
}
