import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../navigation.dart';
import '../settings.dart';
import '../widgets/route_map.dart';

/// F6 경로 상세: 구간별 타임라인, 지도(주차장·역·플랜 B), 주차장 요금·운영시간·기준일.
/// F7 운전 안내 연결: 대표 주차장 좌표로 티맵·네이버 지도 호출.
/// "자리 없어요 → 플랜 B로 안내"(F8)는 4단계에서 붙인다.
class DetailScreen extends StatelessWidget {
  final PlanOption option;
  final PlanResult result;
  final AppSettings settings;
  const DetailScreen({super.key, required this.option, required this.result, required this.settings});

  Future<void> _startNavigation(BuildContext context) async {
    final app = settings.navApp ?? await _chooseNavApp(context);
    if (app == null) return;
    final opened = await openNavigation(app, NavTarget(option.lot.name, option.lot.lat, option.lot.lng));
    if (!opened && context.mounted) {
      ScaffoldMessenger.of(context)
          .showSnackBar(SnackBar(content: Text('${navLabels[app]} 앱이 없어 스토어로 이동했어요.')));
    }
  }

  Future<String?> _chooseNavApp(BuildContext context) async {
    var remember = false;
    return showModalBottomSheet<String>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) => SafeArea(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const ListTile(title: Text('어떤 앱으로 안내할까요?')),
            for (final e in navLabels.entries)
              ListTile(
                leading: const Icon(Icons.navigation_outlined),
                title: Text(e.value),
                onTap: () async {
                  if (remember) await settings.saveNavApp(e.key);
                  if (ctx.mounted) Navigator.of(ctx).pop(e.key);
                },
              ),
            CheckboxListTile(
              value: remember,
              onChanged: (v) => setState(() => remember = v ?? false),
              title: const Text('다음부터 묻지 않기 (설정에서 바꿀 수 있어요)'),
            ),
          ]),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final o = option;
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final muted = TextStyle(color: cs.onSurfaceVariant);
    final b = o.planB;
    final pins = [
      MapPin('lot', o.lot.name, o.lot.lat, o.lot.lng, cs.primary),
      MapPin('station', '${o.station.name}역', o.station.lat, o.station.lng, Colors.blueGrey),
      if (b?.lot != null) MapPin('planb', '플랜 B', b!.lot!.lat, b.lot!.lng, Colors.orange),
    ];
    final c = o.cost;
    return Scaffold(
      appBar: AppBar(title: Text('${o.station.name}역 경유')),
      body: ListView(
        padding: const EdgeInsets.only(bottom: 24),
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('총 ${hm(o.totalMin)} · 왕복 ${won(c.total)}${c.complete ? '' : ' + 주차비 미상'}', style: t.titleLarge),
              Text('${hhmm(o.departAt)} 출발 → ${hhmm(o.arriveAt)} 도착 · ${o.station.lines.join(' · ')}', style: muted),
            ]),
          ),
          RouteMap(pins: pins),
          _Section(title: '구간', children: [
            for (final (i, leg) in o.timeline.indexed)
              _TimelineRow(leg: leg, last: i == o.timeline.length - 1),
          ]),
          _Section(title: '주차장', children: [
            Text(o.lot.name, style: t.titleMedium),
            const SizedBox(height: 4),
            _kv('요금', o.lot.feeText),
            _kv('운영시간', o.lot.hoursText),
            _kv('규모', [
              if (o.lot.capacity != null) '${o.lot.capacity}면',
              if (o.lot.lotType != null) o.lot.lotType!,
              if (o.lot.isTransferLot) '환승주차장',
            ].join(' · ')),
            _kv('역까지', '도보 ${o.lot.walkM}m · ${o.lot.walkMin.round()}분'),
            _kv('데이터 기준일', o.lot.referenceDate ?? '알 수 없음'),
            Text('요금·운영시간은 현장 안내와 다를 수 있어요.', style: muted.copyWith(fontSize: 12)),
          ]),
          _Section(title: '왕복 비용', children: [
            _kv('유류비', won(c.fuel)),
            if (c.toll > 0) _kv('통행료', won(c.toll)),
            _kv('주차비', c.parking == null ? '요금 정보 없음' : '${won(c.parking)} (${c.parkingBasisLabel})'),
            _kv('대중교통', won(c.transit)),
          ]),
          _Section(title: '플랜 B', children: [
            if (b == null)
              const Text('플랜 B를 계산하지 못했어요')
            else ...[
              Text(b.label, style: t.titleSmall),
              _kv('추가 시간', extraMin(b.extraMin)),
              if (b.lot != null) ...[
                _kv('요금', b.lot!.feeText),
                _kv('운영시간', b.lot!.hoursText),
              ],
              if (b.deadline != null) _kv('귀가 마감', b.deadline!.leaveBy == null ? '계산하지 못했어요' : '${hhmm(b.deadline!.leaveBy)}까지 출발'),
            ],
          ]),
          _Section(title: '귀가 마감', children: [
            if (o.deadline?.leaveBy != null) ...[
              Text('${hhmm(o.deadline!.leaveBy)}까지 도착지에서 출발하세요', style: t.titleMedium),
              if (o.deadline!.basis != null) Text(o.deadline!.basis!, style: muted),
            ] else
              Text(o.deadline?.text ?? '귀가 마감을 계산하지 못했어요'),
            for (final n in o.deadline?.notes ?? const <String>[]) Text(n, style: muted.copyWith(fontSize: 12)),
          ]),
          if (o.warnings.isNotEmpty)
            _Section(title: '확인할 점', children: [
              for (final w in o.warnings) Text('· $w', style: TextStyle(color: cs.error)),
            ]),
        ],
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
          child: FilledButton.icon(
            onPressed: () => _startNavigation(context),
            icon: const Icon(Icons.navigation),
            label: Padding(
              padding: const EdgeInsets.symmetric(vertical: 12),
              child: Text(settings.navApp == null ? '운전 안내 시작' : '${navLabels[settings.navApp]}로 운전 안내 시작'),
            ),
          ),
        ),
      ),
    );
  }

  static Widget _kv(String k, String v) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(width: 96, child: Text(k, style: const TextStyle(fontWeight: FontWeight.w500))),
          Expanded(child: Text(v)),
        ]),
      );
}

class _Section extends StatelessWidget {
  final String title;
  final List<Widget> children;
  const _Section({required this.title, required this.children});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 20, 16, 0),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: Theme.of(context).textTheme.labelLarge?.copyWith(color: Theme.of(context).colorScheme.primary)),
          const SizedBox(height: 8),
          ...children,
        ]),
      );
}

class _TimelineRow extends StatelessWidget {
  final TimelineLeg leg;
  final bool last;
  const _TimelineRow({required this.leg, required this.last});

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final icon = switch (leg.kind) {
      'drive' => Icons.directions_car,
      'park_walk' => Icons.local_parking,
      _ => leg.title == '버스' ? Icons.directions_bus : Icons.subway,
    };
    return IntrinsicHeight(
      child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Column(children: [
          CircleAvatar(radius: 14, backgroundColor: cs.primaryContainer, child: Icon(icon, size: 16, color: cs.onPrimaryContainer)),
          if (!last) Expanded(child: VerticalDivider(width: 2, thickness: 2, color: cs.outlineVariant)),
        ]),
        const SizedBox(width: 12),
        Expanded(
          child: Padding(
            padding: const EdgeInsets.only(bottom: 14, top: 4),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('${leg.title} ${hm(leg.minutes)}', style: const TextStyle(fontWeight: FontWeight.w600)),
              Text(leg.detail, style: TextStyle(color: cs.onSurfaceVariant, fontSize: 13)),
            ]),
          ),
        ),
      ]),
    );
  }
}
