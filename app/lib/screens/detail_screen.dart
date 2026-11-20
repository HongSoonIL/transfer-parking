import 'package:material_ui/material_ui.dart';

import '../alarm.dart';
import '../api.dart';
import '../format.dart';
import '../models.dart';
import '../navigation.dart';
import '../settings.dart';
import '../widgets/route_map.dart';

/// F6 경로 상세: 구간별 타임라인, 지도(주차장·역·플랜 B), 주차장 요금·운영시간·기준일.
/// F7 운전 안내 연결: 지금 안내 중인 주차장 좌표로 티맵·네이버 지도 호출.
/// F8 플랜 B 전환: "자리 없어요"를 누르면 서버(replan)가 다음 갈 곳과 귀가 마감을 다시 계산하고, 내비를 다시 부른다.
/// 거기도 차 있으면 다시 누른다. 서버에 계획이 없으면(재시작·12시간 경과) 처음 받은 플랜 B로 안내한다.
/// F9 귀가 마감 알림: 운전 안내를 시작하면 마감 N분 전 알림을 맞추고(설정에서 끌 수 있음), 플랜 B로 바꾸면 다시 맞춘다.
class DetailScreen extends StatefulWidget {
  final PlanOption option;
  final PlanResult result;
  final AppSettings settings;
  // 테스트에서 바꿔 넣는다
  final ApiClient? api;
  final Future<bool> Function(String app, NavTarget target) navigate;
  final DeadlineAlarms? alarms;
  final DateTime Function()? clock;
  const DetailScreen({
    super.key,
    required this.option,
    required this.result,
    required this.settings,
    this.api,
    this.navigate = openNavigation,
    this.alarms,
    this.clock,
  });

  @override
  State<DetailScreen> createState() => _DetailScreenState();
}

class _DetailScreenState extends State<DetailScreen> {
  late Choice _choice = Choice.planned(widget.option);
  final List<String> _fullLotIds = [];
  final List<String> _fullNames = [];
  bool _replanning = false;
  bool _exhausted = false; // 더 안내할 주차장이 없음
  late final DeadlineAlarms _alarms = widget.alarms ?? LocalDeadlineAlarms();
  AlarmPlan? _alarm; // 맞춰 둔 귀가 알림
  String? _alarmNote; // 알림을 못 맞춘 이유 등

  AppSettings get settings => widget.settings;
  PlanOption get option => widget.option;

  /// F9: 지금 안내 중인 곳의 귀가 마감으로 알림을 (다시) 맞춘다. 화면에 보여줄 문구를 돌려준다.
  Future<String?> _setAlarm() async {
    final d = _choice.deadline;
    final lead = settings.alarmLeadMin;
    final now = (widget.clock ?? DateTime.now)();
    final plan = d?.leaveBy == null
        ? null
        : deadlineAlarm(
            leaveBy: d!.leaveBy!,
            leadMin: lead,
            now: now,
            carAt: _choice.lot?.name ?? _choice.navName,
            destLabel: widget.result.destLabel,
            basis: d.basis);
    if (plan == null) {
      if (_alarm != null) await _alarms.cancel(); // 바꾸기 전 마감으로 맞춘 알림은 지운다
      if (mounted) {
        setState(() {
          _alarm = null;
          _alarmNote = alarmSkipReason(d?.leaveBy, lead, now);
        });
      }
      return _alarmNote;
    }
    final r = await _alarms.schedule(plan);
    if (!mounted) return null;
    setState(() {
      _alarm = r.scheduled ? plan : null;
      _alarmNote = !r.scheduled ? r.reason : (r.exact ? null : '정확한 알람 권한이 없어 몇 분 늦게 올 수 있어요');
    });
    return r.scheduled ? '${hhmm(plan.at)}에 귀가 알림을 맞췄어요 (마감 ${hhmm(plan.leaveBy)})' : r.reason;
  }

  Future<void> _clearAlarm() async {
    await _alarms.cancel();
    if (mounted) {
      setState(() {
        _alarm = null;
        _alarmNote = null;
      });
    }
  }

  Future<void> _changeLead(int m) async {
    await settings.saveAlarm(leadMin: m);
    if (_alarm != null) {
      final msg = await _setAlarm();
      if (msg != null && mounted) _snack(msg);
    } else if (mounted) {
      setState(() {});
    }
  }

  Future<void> _startNavigation() async {
    if (settings.alarmAuto && _alarm == null && _alarmNote == null) {
      final msg = await _setAlarm();
      if (msg != null && mounted) _snack(msg);
    }
    if (!mounted) return;
    final app = settings.navApp ?? await _chooseNavApp(context);
    if (app == null) return;
    final c = _choice;
    final opened = await widget.navigate(app, NavTarget(c.navName, c.navLat, c.navLng));
    if (!opened && mounted) _snack('${navLabels[app]} 앱이 없어 스토어로 이동했어요.');
  }

  void _snack(String text) => ScaffoldMessenger.of(context)
      .showSnackBar(SnackBar(content: Text(text), duration: const Duration(seconds: 6)));

  /// F8: 지금 주차장을 '자리 없음'으로 보내고 다음 갈 곳으로 내비를 다시 부른다.
  Future<void> _noSpace() async {
    final lot = _choice.lot;
    if (lot == null || _replanning) return;
    final full = [..._fullLotIds, lot.lotId];
    setState(() => _replanning = true);
    String message;
    try {
      final id = widget.result.planId;
      if (id == null) throw ApiException('계획 번호가 없어요');
      final r = await (widget.api ?? ApiClient(settings.apiBaseUrl)).replan(id, option.rank, full);
      if (!mounted) return;
      if (!r.found || r.current == null) {
        setState(() {
          _markFull(lot);
          _exhausted = true;
        });
        _snack(r.message);
        return;
      }
      setState(() {
        _markFull(lot);
        _choice = r.current!;
      });
      message = r.message;
    } on ApiException catch (e) {
      // 서버에 계획이 없거나 연결이 안 되면 처음 받은 플랜 B로 (처음 대표 주차장에서만 가능)
      if (!mounted) return;
      final b = _choice.planB;
      if (b == null || _choice.switched) {
        _snack('플랜 B를 다시 계산하지 못했어요: ${e.message}');
        return;
      }
      setState(() {
        _markFull(lot);
        _choice = Choice.fromPlanB(b, widget.result);
      });
      message = '서버에서 다시 계산하지 못해 처음 받은 플랜 B로 안내해요 (${e.message})';
    } finally {
      if (mounted) setState(() => _replanning = false);
    }
    _alarmNote = null;
    if (_alarm != null) {
      // 귀가 마감이 바뀌었을 수 있다 (다른 역은 막차·운영 종료가 다르다)
      await _setAlarm();
      if (_alarm != null) message += ' · 귀가 알림을 ${hhmm(_alarm!.at)}로 다시 맞췄어요';
    }
    if (!mounted) return;
    _snack(message);
    await _startNavigation();
  }

  void _markFull(LotInfo lot) {
    _fullLotIds.add(lot.lotId);
    _fullNames.add(lot.name);
  }

  Future<String?> _chooseNavApp(BuildContext context) async {
    var remember = false;
    return showModalBottomSheet<String>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setState) => SafeArea(
          child: Column(mainAxisSize: MainAxisSize.min, children: [
            const ListTile(title: Text('어떤 앱으로 안내할까요?')),
            for (final e in availableNavLabels().entries)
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
    final ch = _choice;
    final lot = ch.lot;
    final station = ch.station;
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final muted = TextStyle(color: cs.onSurfaceVariant);
    final b = ch.planB;
    final pins = [
      if (lot != null)
        MapPin('lot', lot.name, lot.lat, lot.lng, cs.primary)
      else
        MapPin('lot', ch.navName, ch.navLat, ch.navLng, cs.primary),
      if (station != null) MapPin('station', '${station.name}역', station.lat, station.lng, Colors.blueGrey),
      if (b?.lot != null) MapPin('planb', '플랜 B', b!.lot!.lat, b.lot!.lng, Colors.orange),
    ];
    final c = o.cost;
    return Scaffold(
      appBar: AppBar(title: Text('${o.station.name}역 경유')),
      body: ListView(
        padding: const EdgeInsets.only(bottom: 24),
        children: [
          if (ch.switched) _SwitchedBanner(choice: ch, fullNames: _fullNames),
          if (widget.result.quotaExceeded)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
              child: Text('오늘 대중교통 조회 한도를 다 썼지만, 플랜 B 전환은 새 조회 없이 계산해요.',
                  style: muted.copyWith(fontSize: 12)),
            ),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 12),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text('총 ${hm(o.totalMin)} · 왕복 ${won(c.total)}${c.complete ? '' : ' + 주차비 미상'}', style: t.titleLarge),
              Text('${hhmm(o.departAt)} 출발 → ${hhmm(o.arriveAt)} 도착 · ${o.station.lines.join(' · ')}', style: muted),
            ]),
          ),
          RouteMap(pins: pins),
          _Section(title: '구간', children: [
            if (ch.switched)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Text(
                    '처음 계획 기준이에요. 바꾼 곳은 ${extraMin(ch.extraMin)}'
                    '${ch.transitLabel == null ? '' : ' · ${ch.transitLabel}'}',
                    style: muted.copyWith(fontSize: 12)),
              ),
            for (final (i, leg) in o.timeline.indexed) _TimelineRow(leg: leg, last: i == o.timeline.length - 1),
          ]),
          _Section(title: '주차장', children: [
            if (lot == null)
              Text('도착지(${ch.navName}) 근처 주차장 정보가 없어요. 도착지로 안내해요.')
            else ...[
              Text(lot.name, style: t.titleMedium),
              if (ch.parkingStatus != null) ...[
                const SizedBox(height: 4),
                Text(ch.parkingStatus!.text, style: t.bodyLarge?.copyWith(fontWeight: FontWeight.w600)),
                Text(ch.parkingStatus!.basis, style: muted.copyWith(fontSize: 12)),
              ],
              const SizedBox(height: 4),
              _kv('요금', lot.feeText),
              _kv('운영시간', lot.hoursText),
              _kv('규모', [
                if (lot.capacity != null) '${lot.capacity}면',
                if (lot.lotType != null) lot.lotType!,
                if (lot.isTransferLot) '환승주차장',
              ].join(' · ')),
              _kv(station == null ? '도착지까지' : '역까지', '도보 ${lot.walkM}m · ${lot.walkMin.round()}분'),
              _kv('데이터 기준일', lot.referenceDate ?? '알 수 없음'),
              Text('요금·운영시간은 현장 안내와 다를 수 있어요.', style: muted.copyWith(fontSize: 12)),
            ],
          ]),
          _Section(title: ch.switched ? '왕복 비용 (처음 계획 기준)' : '왕복 비용', children: [
            _kv('유류비', won(c.fuel)),
            if (c.toll > 0) _kv('통행료', won(c.toll)),
            _kv('주차비', c.parking == null ? '요금 정보 없음' : '${won(c.parking)} (${c.parkingBasisLabel})'),
            _kv('대중교통', won(c.transit)),
          ]),
          _Section(title: '플랜 B', children: [
            if (b == null)
              Text(ch.switched || _exhausted
                  ? '여기도 차 있으면 더 안내할 주차장이 없어요. 도착지 근처 다른 주차장을 찾아 주세요.'
                  : '플랜 B를 계산하지 못했어요')
            else ...[
              Text(b.label, style: t.titleSmall),
              _kv('추가 시간', extraMin(b.extraMin)),
              if (b.parkingStatus != null) _kv('주차 상태', b.parkingStatus!.text),
              if (b.lot != null) ...[
                _kv('요금', b.lot!.feeText),
                _kv('운영시간', b.lot!.hoursText),
              ],
              if (b.deadline != null)
                _kv('귀가 마감', b.deadline!.leaveBy == null ? '계산하지 못했어요' : '${hhmm(b.deadline!.leaveBy)}까지 출발'),
            ],
          ]),
          _Section(title: '귀가 마감', children: [
            if (ch.deadline?.leaveBy != null) ...[
              Text('${hhmm(ch.deadline!.leaveBy)}까지 도착지에서 출발하세요', style: t.titleMedium),
              if (ch.deadline!.basis != null) Text(ch.deadline!.basis!, style: muted),
            ] else
              Text(ch.deadline?.text.isNotEmpty == true ? ch.deadline!.text : '귀가 마감을 계산하지 못했어요'),
            for (final n in ch.deadline?.notes ?? const <String>[]) Text(n, style: muted.copyWith(fontSize: 12)),
            _AlarmRow(
              alarm: _alarm,
              note: _alarmNote,
              leadMin: settings.alarmLeadMin,
              enabled: ch.deadline?.leaveBy != null,
              onToggle: (on) async {
                if (on) {
                  final msg = await _setAlarm();
                  if (msg != null && mounted) _snack(msg);
                } else {
                  await _clearAlarm();
                }
              },
              onLead: _changeLead,
            ),
          ]),
          if (o.warnings.isNotEmpty && !ch.switched)
            _Section(title: '확인할 점', children: [
              for (final w in o.warnings) Text('· $w', style: TextStyle(color: cs.error)),
            ]),
        ],
      ),
      bottomNavigationBar: SafeArea(
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            FilledButton.icon(
              onPressed: _startNavigation,
              icon: const Icon(Icons.navigation),
              label: Padding(
                padding: const EdgeInsets.symmetric(vertical: 12),
                child: Text(settings.navApp == null ? '운전 안내 시작' : '${navLabels[settings.navApp]}로 운전 안내 시작'),
              ),
            ),
            const SizedBox(height: 8),
            OutlinedButton.icon(
              key: const Key('no-space'),
              onPressed: lot == null || _exhausted || _replanning ? null : _noSpace,
              icon: _replanning
                  ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.alt_route),
              label: Padding(
                padding: const EdgeInsets.symmetric(vertical: 10),
                child: Text(_exhausted ? '더 안내할 주차장이 없어요' : '자리 없어요 → 플랜 B로 안내'),
              ),
            ),
          ]),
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

/// F9 귀가 알림 켜기·끄기와 몇 분 전에 알릴지
class _AlarmRow extends StatelessWidget {
  final AlarmPlan? alarm;
  final String? note;
  final int leadMin;
  final bool enabled;
  final ValueChanged<bool> onToggle;
  final ValueChanged<int> onLead;
  const _AlarmRow({
    required this.alarm,
    required this.note,
    required this.leadMin,
    required this.enabled,
    required this.onToggle,
    required this.onLead,
  });

  @override
  Widget build(BuildContext context) {
    final a = alarm;
    final sub = a != null ? '${hhmm(a.at)}에 알려요${note == null ? '' : ' · $note'}' : (note ?? '꺼져 있어요');
    return Row(children: [
      Expanded(
        child: SwitchListTile(
          key: const Key('alarm-switch'),
          contentPadding: EdgeInsets.zero,
          value: a != null,
          onChanged: enabled ? onToggle : null,
          title: Text('마감 $leadMin분 전 알림'),
          subtitle: Text(sub),
        ),
      ),
      PopupMenuButton<int>(
        tooltip: '알림 시간 바꾸기',
        icon: const Icon(Icons.schedule),
        initialValue: leadMin,
        onSelected: onLead,
        itemBuilder: (_) => [for (final m in alarmLeadChoices) PopupMenuItem(value: m, child: Text('$m분 전'))],
      ),
    ]);
  }
}

class _SwitchedBanner extends StatelessWidget {
  final Choice choice;
  final List<String> fullNames;
  const _SwitchedBanner({required this.choice, required this.fullNames});

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    final d = choice.deadline?.leaveBy;
    final on = TextStyle(color: cs.onTertiaryContainer);
    return Card(
      margin: const EdgeInsets.fromLTRB(16, 0, 16, 12),
      color: cs.tertiaryContainer,
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('플랜 B로 바꿨어요 · ${choice.label}', style: on.copyWith(fontWeight: FontWeight.w600)),
          Text('${extraMin(choice.extraMin)} · 귀가 마감 ${d == null ? '계산하지 못했어요' : '${hhmm(d)}까지 출발'}', style: on),
          Text('자리 없던 곳: ${fullNames.join(', ')}', style: on.copyWith(fontSize: 12)),
        ]),
      ),
    );
  }
}

class _Section extends StatelessWidget {
  final String title;
  final List<Widget> children;
  const _Section({required this.title, required this.children});
  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 20, 16, 0),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title,
              style: Theme.of(context).textTheme.labelLarge?.copyWith(color: Theme.of(context).colorScheme.primary)),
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
          CircleAvatar(
              radius: 14, backgroundColor: cs.primaryContainer, child: Icon(icon, size: 16, color: cs.onPrimaryContainer)),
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
