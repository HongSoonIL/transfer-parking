import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../format.dart';
import '../models.dart';
import '../settings.dart';
import 'detail_screen.dart';

/// F3 후보 역 비교 목록 · F4 비교 기준 · F5 정렬(빠른 순·저렴한 순).
/// 정렬마다 서버가 후보를 다시 고르므로(상위 5개) 정렬을 바꾸면 다시 요청하고, 결과는 정렬별로 기억한다.
class ResultsScreen extends StatefulWidget {
  final AppSettings settings;
  final PlanQuery query;
  const ResultsScreen({super.key, required this.settings, required this.query});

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
      final r = await ApiClient(widget.settings.apiBaseUrl).plan(widget.query.withOrder(order));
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
      body: Column(children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
          child: SegmentedButton<String>(
            segments: const [
              ButtonSegment(value: 'fast', label: Text('빠른 순'), icon: Icon(Icons.bolt)),
              ButtonSegment(value: 'cheap', label: Text('저렴한 순'), icon: Icon(Icons.savings_outlined)),
            ],
            selected: {_order},
            onSelectionChanged: _loading ? null : (v) => _setOrder(v.first),
          ),
        ),
        Expanded(
          child: _loading && r == null
              ? const _Loading()
              : err != null && r == null
                  ? _Error(message: err, onRetry: _load)
                  : r == null
                      ? const SizedBox.shrink()
                      : ResultList(result: r, settings: widget.settings),
        ),
      ]),
    );
  }
}

class _Loading extends StatelessWidget {
  const _Loading();
  @override
  Widget build(BuildContext context) => const Center(
        child: Padding(
          padding: EdgeInsets.all(32),
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            CircularProgressIndicator(),
            SizedBox(height: 20),
            Text('후보 역마다 운전·대중교통 시간을 계산하고 있어요.\n처음 가는 길은 30초쯤 걸릴 수 있어요.',
                textAlign: TextAlign.center),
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
            Icon(Icons.cloud_off, size: 40, color: Theme.of(context).colorScheme.error),
            const SizedBox(height: 12),
            Text(message, textAlign: TextAlign.center),
            const SizedBox(height: 16),
            OutlinedButton(onPressed: onRetry, child: const Text('다시 시도')),
          ]),
        ),
      );
}

class ResultList extends StatelessWidget {
  final PlanResult result;
  final AppSettings settings;
  const ResultList({super.key, required this.result, required this.settings});

  @override
  Widget build(BuildContext context) {
    final r = result;
    final cs = Theme.of(context).colorScheme;
    final muted = TextStyle(color: cs.onSurfaceVariant, fontSize: 13);
    final drive = r.baselines.where((b) => b.kind == 'drive_through').firstOrNull;
    final ret = r.returnAt == null ? '귀가 예정 없음' : '귀가 예정 ${hhmm(r.returnAt)}';
    return ListView(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 24),
      children: [
        Text('${r.departNow ? '지금' : dateTimeLabel(r.departAt)} 출발 · $ret · ${r.dayLabel}', style: muted),
        Text(r.fuelText, style: muted),
        for (final n in r.notices) _Notice(text: n),
        const SizedBox(height: 12),
        Text('비교 기준', style: Theme.of(context).textTheme.titleSmall),
        const SizedBox(height: 4),
        for (final b in r.baselines) _BaselineRow(b),
        const SizedBox(height: 16),
        if (r.options.isEmpty)
          Padding(
              padding: const EdgeInsets.all(24),
              child: Center(
                  child: Text(r.quotaExceeded
                      ? '대중교통 조회 한도 때문에 후보 역을 계산하지 못했어요.'
                      : '조건에 맞는 후보 역이 없어요.'))),
        for (final o in r.options)
          _OptionCard(
            option: o,
            drive: drive,
            onTap: () => Navigator.of(context).push(MaterialPageRoute(
              builder: (_) => DetailScreen(option: o, result: r, settings: settings),
            )),
          ),
        if (r.dominated.isNotEmpty) Text('자가용으로 끝까지보다 느리고 비싸서 뺀 역: ${r.dominated.join(', ')}', style: muted),
        for (final s in r.skipped) Text('계산하지 못한 역: $s', style: muted),
      ],
    );
  }
}

/// 결과 전체 안내 (예: TMAP 대중교통 일일 한도 초과)
class _Notice extends StatelessWidget {
  final String text;
  const _Notice({required this.text});
  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Card(
      margin: const EdgeInsets.only(top: 12),
      color: cs.errorContainer,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(Icons.info_outline, size: 18, color: cs.onErrorContainer),
          const SizedBox(width: 8),
          Expanded(child: Text(text, style: TextStyle(color: cs.onErrorContainer, fontSize: 13))),
        ]),
      ),
    );
  }
}

class _BaselineRow extends StatelessWidget {
  final BaselineInfo b;
  const _BaselineRow(this.b);
  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final icon = b.kind == 'drive_through' ? Icons.directions_car_outlined : Icons.directions_transit_outlined;
    final value = b.ok ? '${hm(b.totalMin)} · 왕복 ${won(b.cost)}${b.costComplete ? '' : ' + 주차비 미상'}' : '계산하지 못했어요';
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 3),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 18, color: cs.onSurfaceVariant),
        const SizedBox(width: 8),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text('${b.label} · $value'),
            if (b.detail.isNotEmpty)
              Text(b.detail, style: TextStyle(fontSize: 12, color: cs.onSurfaceVariant), maxLines: 2),
          ]),
        ),
      ]),
    );
  }
}

/// '자가용보다 12분 빠르고 3,000원 저렴해요'
String? compareToDrive(PlanOption o, BaselineInfo? d) {
  if (d == null || !d.ok || d.totalMin == null) return null;
  final dt = d.totalMin! - o.totalMin;
  final parts = <String>[];
  if (dt.abs() >= 3) parts.add(dt > 0 ? '$dt분 빠름' : '${-dt}분 느림');
  if (d.cost != null && d.costComplete && o.cost.complete) {
    final dc = d.cost! - o.cost.total;
    if (dc.abs() >= 500) parts.add(dc > 0 ? '${won(dc)} 저렴' : '${won(-dc)} 비쌈');
  }
  return parts.isEmpty ? '자가용과 비슷해요' : '자가용보다 ${parts.join(' · ')}';
}

class _OptionCard extends StatelessWidget {
  final PlanOption option;
  final BaselineInfo? drive;
  final VoidCallback onTap;
  const _OptionCard({required this.option, required this.drive, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final o = option;
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final muted = TextStyle(color: cs.onSurfaceVariant);
    final cmp = compareToDrive(o, drive);
    final b = o.planB;
    final d = o.deadline;
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              CircleAvatar(radius: 12, child: Text('${o.rank}', style: const TextStyle(fontSize: 12))),
              const SizedBox(width: 8),
              Expanded(child: Text('${o.station.name}역 경유', style: t.titleMedium)),
              Text(o.station.lines.join(' · '), style: muted.copyWith(fontSize: 12)),
            ]),
            const SizedBox(height: 8),
            Text('총 ${hm(o.totalMin)} · 왕복 ${won(o.cost.total)}${o.cost.complete ? '' : ' + 주차비 미상'}',
                style: t.titleLarge?.copyWith(fontSize: 19)),
            if (cmp != null) Text(cmp, style: TextStyle(color: cs.primary)),
            const SizedBox(height: 4),
            Text('${o.routeLabel} · ${hhmm(o.departAt)} 출발 → ${hhmm(o.arriveAt)} 도착', style: muted),
            Text('${o.lot.name} · 도보 ${o.lot.walkMin.round()}분', style: muted),
            const Divider(height: 20),
            if (o.parkingStatus != null) _Line(icon: parkingIcon(o.parkingStatus!), text: o.parkingStatus!.text),
            _Line(
              icon: Icons.alt_route,
              text: b == null
                  ? '플랜 B를 계산하지 못했어요'
                  : '플랜 B: ${b.label} (${extraMin(b.extraMin)})'
                      '${b.parkingStatus == null ? '' : ' · ${b.parkingStatus!.text}'}',
            ),
            _Line(
              icon: Icons.nightlight_outlined,
              text: d?.leaveBy == null
                  ? '귀가: 마감을 계산하지 못했어요'
                  : '귀가: ${hhmm(d!.leaveBy)}까지 출발하세요 (${d.limitedBy == 'last_train' ? '막차' : '주차장 운영 종료'} 기준)',
            ),
            for (final w in o.warnings) _Line(icon: Icons.warning_amber_rounded, text: w, color: cs.error),
          ]),
        ),
      ),
    );
  }
}

/// 주차 상태 아이콘 (색 대신 모양으로도 구분)
IconData parkingIcon(ParkingStatusInfo s) => switch (s.level) {
      'relaxed' => Icons.local_parking,
      'crowded' => Icons.do_not_disturb_on_outlined,
      _ => Icons.error_outline,
    };

class _Line extends StatelessWidget {
  final IconData icon;
  final String text;
  final Color? color;
  const _Line({required this.icon, required this.text, this.color});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Icon(icon, size: 16, color: color ?? Theme.of(context).colorScheme.onSurfaceVariant),
          const SizedBox(width: 6),
          Expanded(child: Text(text, style: TextStyle(fontSize: 13.5, color: color))),
        ]),
      );
}
