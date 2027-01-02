import 'package:flutter_svg/flutter_svg.dart';
import 'package:material_ui/material_ui.dart';

import '../alarm.dart';
import '../api.dart';
import '../format.dart';
import '../models.dart';
import '../navigation.dart';
import '../route_legs.dart';
import '../settings.dart';
import '../ui/gokkal.dart';
import '../ui/icons.dart';
import '../ui/kit.dart';
import '../ui/lines.dart';
import '../ui/route_line.dart';
import '../ui/theme.dart';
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
  late DateTime _arriveAt = widget.option.arriveAt; // _choice로 갈 때 도착지에 닿는 시각
  final List<String> _fullLotIds = [];
  final List<String> _fullNames = [];
  bool _replanning = false;
  bool _exhausted = false; // 더 안내할 주차장이 없음
  bool _reopened = false; // 바꾼 곳으로 내비를 열었음
  late final DeadlineAlarms _alarms = widget.alarms ?? LocalDeadlineAlarms();
  AlarmPlan? _alarm; // 맞춰 둔 귀가 알림
  String? _alarmNote; // 알림을 못 맞춘 이유 등
  bool _alarmOff = false; // 여기서 직접 껐다. 운전 안내를 다시 시작해도 켜지 않는다

  AppSettings get settings => widget.settings;
  PlanOption get option => widget.option;

  /// F9: 지금 안내 중인 곳의 귀가 마감으로 알림을 (다시) 맞춘다. 화면에 보여줄 문구를 돌려준다.
  /// byHand: 알림 스위치를 직접 켰을 때. 거절했던 정확한 알람 권한을 다시 묻는다.
  Future<String?> _setAlarm({bool byHand = false}) async {
    final d = _choice.deadline;
    final lead = settings.alarmLeadMin;
    final now = (widget.clock ?? DateTime.now)();
    final plan = d?.leaveBy == null
        ? null
        : deadlineAlarm(
            leaveBy: d!.leaveBy!,
            leadMin: lead,
            now: now,
            arriveAt: _arriveAt,
            carAt: _choice.lot?.name ?? _choice.navName,
            destLabel: widget.result.destLabel,
            basis: d.basis);
    if (plan == null) {
      if (_alarm != null) await _alarms.cancel(); // 바꾸기 전 마감으로 맞춘 알림은 지운다
      if (mounted) {
        setState(() {
          _alarm = null;
          _alarmNote = d?.open ?? false
              ? '마감이 없어 알림도 필요 없어요'
              : alarmSkipReason(d?.leaveBy, lead, now, arriveAt: _arriveAt);
        });
      }
      return _alarmNote;
    }
    final ask = byHand || !settings.exactAlarmDeclined;
    final r = await _alarms.schedule(plan, askExact: ask);
    if (ask && !r.exact) await settings.rememberExactAlarmDeclined();
    if (!mounted) return null;
    setState(() {
      _alarm = r.scheduled ? plan : null;
      _alarmNote = !r.scheduled ? r.reason : (r.exact ? null : '정확한 알람 권한이 없어 최대 1시간 늦게 올 수 있어요');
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

  /// 내비를 열었으면 true. 앱을 고르지 않았거나 앱이 없어 스토어로 갔으면 false.
  Future<bool> _startNavigation() async {
    if (settings.alarmAuto && !_alarmOff && _alarm == null && _alarmNote == null) {
      final msg = await _setAlarm();
      if (msg != null && mounted) _snack(msg);
    }
    if (!mounted) return false;
    final app = settings.navApp ?? await _chooseNavApp(context);
    if (app == null) return false;
    final c = _choice;
    final opened = await widget.navigate(app, NavTarget(c.navName, c.navLat, c.navLng));
    if (!opened && mounted) _snack('${navLabels[app]} 앱이 없어 스토어로 이동했어요.');
    return opened;
  }

  void _snack(String text) => ScaffoldMessenger.of(context)
      .showSnackBar(SnackBar(content: Text(text), duration: const Duration(seconds: 6)));

  /// F8: 지금 주차장을 '자리 없음'으로 보내고 다음 갈 곳으로 내비를 다시 부른다.
  Future<void> _noSpace() async {
    final lot = _choice.lot;
    if (lot == null || _replanning) return;
    final full = [..._fullLotIds, lot.lotId];
    setState(() {
      _replanning = true;
      _reopened = false;
    });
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
      setState(() => _switchTo(r.current!, lot));
      message = r.message;
    } on ApiException catch (e) {
      // 서버에 계획이 없거나 연결이 안 되면 처음 받은 플랜 B로 (처음 대표 주차장에서만 가능)
      if (!mounted) return;
      final b = _choice.planB;
      if (b == null || _choice.switched) {
        _snack('플랜 B를 다시 계산하지 못했어요: ${e.message}');
        return;
      }
      setState(() => _switchTo(Choice.fromPlanB(b, widget.result), lot));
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
    final opened = await _startNavigation();
    if (mounted) setState(() => _reopened = opened);
  }

  void _switchTo(Choice next, LotInfo full) {
    _markFull(full);
    _choice = next;
    _arriveAt = _arriveAt.add(Duration(minutes: next.extraMin));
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
          child: Padding(
            padding: const EdgeInsets.fromLTRB(8, 18, 8, 4),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(16, 0, 16, 8),
                child: Text('어떤 앱으로 안내할까요?', style: jua(20)),
              ),
              for (final e in availableNavLabels().entries)
                ListTile(
                  leading: const Ico(AppIcon.navigate, size: 22, color: AppColors.brand),
                  title: Text(e.value, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
                  onTap: () async {
                    if (remember) await settings.saveNavApp(e.key);
                    if (ctx.mounted) Navigator.of(ctx).pop(e.key);
                  },
                ),
              CheckboxListTile(
                value: remember,
                onChanged: (v) => setState(() => remember = v ?? false),
                controlAffinity: ListTileControlAffinity.leading,
                title: const Text('다음부터 묻지 않기 (설정에서 바꿀 수 있어요)',
                    style: TextStyle(fontSize: 14, color: AppColors.sub)),
              ),
            ]),
          ),
        ),
      ),
    );
  }

  Future<void> _toggleAlarm(bool on) async {
    _alarmOff = !on;
    if (on) {
      final msg = await _setAlarm(byHand: true);
      if (msg != null && mounted) _snack(msg);
    } else {
      await _clearAlarm();
    }
  }

  @override
  Widget build(BuildContext context) {
    final o = option;
    final ch = _choice;
    final legs = routeLegs(o);
    final lot = ch.lot;
    final b = ch.planB;
    final c = o.cost;
    final status = ch.parkingStatus;
    final tooLate = ch.deadline?.passesBefore(_arriveAt) ?? false;

    final map = _MapCard(option: o, choice: ch);
    final rail = AppCard(
      padding: const EdgeInsets.fromLTRB(10, 15, 14, 3),
      child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (ch.switched)
          Padding(
            padding: const EdgeInsets.fromLTRB(6, 0, 0, 10),
            child: Text(
                keepAll('처음 계획 기준이에요. 바꾼 곳은 ${extraMin(ch.extraMin)}'
                    '${ch.transitLabel == null ? '' : ' · ${ch.transitLabel}'}'),
                style: const TextStyle(fontSize: 12.5, color: AppColors.sub)),
          ),
        RouteRail.option(
          o,
          originLabel: widget.result.originLabel,
          destLabel: widget.result.destLabel,
          lotNote: ch.switched || status == null || status.level == 'relaxed'
              ? null
              : _LotNote(status: status, hasPlanB: b != null),
        ),
      ]),
    );
    final lotCard = SecCard(
      title: ch.switched ? '지금 가는 주차장' : '주차장',
      children: [
        if (lot == null)
          Text(keepAll('도착지(${ch.navName}) 근처 주차장 정보가 없어요. 도착지로 안내해요.'))
        else ...[
          Text(lot.name, style: jua(19)),
          if (status != null) ...[
            const SizedBox(height: 7),
            Align(alignment: Alignment.centerLeft, child: StatusChip(status)),
            Padding(
              padding: const EdgeInsets.only(top: 4, left: 2),
              child: Text(status.basis, style: const TextStyle(fontSize: 12, color: AppColors.faint)),
            ),
          ],
          const SizedBox(height: 2),
          Kv('요금', lot.feeText),
          Kv('운영시간', lot.hoursText),
          if (lot.capacity != null || lot.lotType != null || lot.isTransferLot)
            Kv('규모', [
              if (lot.capacity != null) '${lot.capacity}면',
              ?lot.lotType,
              if (lot.isTransferLot) '환승주차장',
            ].join(' · ')),
          Kv('${ch.station?.spot ?? '도착지'}까지', '도보 ${lot.walkM}m · ${lot.walkMin.round()}분'),
          if (_fullNames.isNotEmpty) Kv('자리 없던 곳', _fullNames.join(', '), muted: true, valueKey: const Key('full-lots')),
          Kv('데이터 기준일', lot.referenceDate ?? '알 수 없음', muted: true),
          const Padding(
            padding: EdgeInsets.only(top: 8),
            child: Text('요금·운영시간은 현장 안내와 다를 수 있어요.', style: TextStyle(fontSize: 12, color: AppColors.faint)),
          ),
        ],
      ],
    );
    final night = _NightCard(
      deadline: ch.deadline,
      tooLate: tooLate,
      switched: ch.switched,
      alarm: _alarm,
      note: _alarmNote,
      leadMin: settings.alarmLeadMin,
      onToggle: _toggleAlarm,
      onLead: _changeLead,
    );
    final planBCard = SecCard(
      title: ch.switched ? '여기도 자리 없으면' : '플랜 B · 자리 없으면',
      children: [
        if (b == null)
          Text(keepAll(ch.switched || _exhausted
              ? '더 안내할 주차장이 없어요. 도착지 근처 다른 주차장을 찾아 주세요.'
              : '플랜 B를 계산하지 못했어요'))
        else ...[
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Padding(padding: EdgeInsets.only(top: 1), child: Ico(AppIcon.planB, size: 18, color: AppColors.coneDeep)),
            const SizedBox(width: 6),
            Expanded(child: Text(b.label, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
          ]),
          if (b.parkingStatus != null) ...[
            const SizedBox(height: 6),
            Align(alignment: Alignment.centerLeft, child: StatusChip(b.parkingStatus!)),
          ],
          Kv('추가 시간', extraMin(b.extraMin)),
          if (b.lot != null) ...[
            Kv('요금', b.lot!.feeText),
            Kv('운영시간', b.lot!.hoursText),
          ],
          if (b.deadline != null)
            Kv(
                '귀가 마감',
                b.deadline!.open
                    ? '없어요 (24시간 주차장)'
                    : b.deadline!.leaveBy == null
                        ? '계산하지 못했어요'
                        : keepAll(b.deadline!.leaveText(_arriveAt.add(Duration(minutes: b.extraMin))))),
        ],
      ],
    );
    final costCard = SecCard(title: ch.switched ? '왕복 비용 (처음 계획 기준)' : '왕복 비용', children: [
      Kv('유류비', won(c.fuel)),
      if (c.toll > 0) Kv('통행료', won(c.toll)),
      Kv('주차비', c.parking == null ? '요금 정보 없음' : '${won(c.parking)} (${c.parkingBasisLabel})'),
      Kv('대중교통', fareText(c.transit, c.transitUnknown)),
    ]);

    return Scaffold(
      appBar: AppBar(
        title: Row(children: [
          Flexible(child: Text('${o.station.label} 경유', overflow: TextOverflow.ellipsis)),
          LineBadges(legs: legs, fallback: o.station.lines, max: 2),
        ]),
      ),
      body: ListView(
        padding: const EdgeInsets.only(bottom: 20),
        children: [
          if (widget.result.quotaExceeded)
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 0, 20, 4),
              child: Text(keepAll('오늘 대중교통 조회 한도를 다 썼지만, 플랜 B 전환은 새 조회 없이 계산해요.'),
                  style: const TextStyle(fontSize: 12, color: AppColors.sub)),
            ),
          if (ch.switched) ...[
            _SwitchedTalk(choice: ch, reopened: _reopened),
            lotCard,
            night,
            planBCard,
            map,
            rail,
            costCard,
          ] else ...[
            map,
            rail,
            lotCard,
            night,
            planBCard,
            costCard,
            if (o.warnings.isNotEmpty)
              SecCard(title: '확인할 점', children: [for (final w in o.warnings) WarningRow(w)]),
          ],
        ],
      ),
      bottomNavigationBar: BottomPanel(children: [
        if (!ch.switched)
          _DeadlineLine(
              deadline: ch.deadline, tooLate: tooLate, alarmOn: _alarm != null, leadMin: settings.alarmLeadMin),
        PrimaryButton(
          icon: AppIcon.navigate,
          label: settings.navApp == null ? '운전 안내 시작' : '${withRo(navLabels[settings.navApp]!)} 운전 안내 시작',
          onPressed: _startNavigation,
        ),
        const SizedBox(height: 8),
        SecondaryButton(
          key: const Key('no-space'),
          busy: _replanning,
          onPressed: lot == null || _exhausted || _replanning ? null : _noSpace,
          label: _exhausted
              ? '더 안내할 주차장이 없어요'
              : ch.switched
                  ? '여기도 자리 없어요 → 다음 플랜 B'
                  : '자리 없어요 → 플랜 B로 안내',
        ),
      ]),
    );
  }
}

/// 지도 + 총 시간·왕복 비용 (왼쪽 아래 검은 알약)
class _MapCard extends StatelessWidget {
  final PlanOption option;
  final Choice choice;
  const _MapCard({required this.option, required this.choice});

  /// 환승 지점 핀: 그곳에서 타는 것의 색
  static Color _pinColor(StationInfo s) => switch (s.kind) {
        'bus_stop' => lineColor('bus', '', 'express'),
        'terminal' => lineColor('bus', '', 'intercity'),
        _ when s.lines.isEmpty => AppColors.ink,
        'rail' => lineColor('train', s.lines.first),
        _ => lineColor('subway', s.lines.first),
      };

  @override
  Widget build(BuildContext context) {
    final ch = choice;
    final lot = ch.lot;
    final station = ch.station;
    final b = ch.planB;
    final c = option.cost;
    final pins = [
      if (lot != null)
        MapPin('lot', lot.name, lot.lat, lot.lng, AppColors.brand)
      else
        MapPin('lot', ch.navName, ch.navLat, ch.navLng, AppColors.brand),
      if (station != null)
        MapPin('station', station.label, station.lat, station.lng, _pinColor(station)),
      if (b?.lot != null) MapPin('planb', '플랜 B', b!.lot!.lat, b.lot!.lng, AppColors.cone),
    ];
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 4, 16, 0),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(26),
        child: Stack(children: [
          RouteMap(pins: pins, height: 176),
          Positioned(
            left: 10,
            bottom: 10,
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 7),
              decoration: BoxDecoration(color: AppColors.ink, borderRadius: BorderRadius.circular(16)),
              child: Text.rich(
                TextSpan(children: [
                  TextSpan(text: hm(option.totalMin), style: jua(16, color: Colors.white)),
                  TextSpan(
                    text: '  왕복 ${won(c.total)}${c.complete ? '' : ' (${c.missingLabel})'}',
                    style: const TextStyle(
                        fontSize: 12.5, fontWeight: FontWeight.w600, color: AppColors.nightSub, fontFeatures: tabular),
                  ),
                ]),
              ),
            ),
          ),
        ]),
      ),
    );
  }
}

/// 세로 노선도 P 줄 아래: 자리가 없을 수 있을 때 고깔이가 알려 준다
class _LotNote extends StatelessWidget {
  final ParkingStatusInfo status;
  final bool hasPlanB;
  const _LotNote({required this.status, required this.hasPlanB});

  @override
  Widget build(BuildContext context) {
    final l = statusLook(status.level);
    return Padding(
      padding: const EdgeInsets.only(top: 8, bottom: 2),
      child: GokkalTalk(
        gap: 6,
        gokkal: const Gokkal(mood: GokkalMood.worried, size: 34),
        bubble: Bubble(
          color: l.bg,
          padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 7),
          child: Text.rich(
            TextSpan(children: [
              TextSpan(text: '${status.text}.', style: TextStyle(fontWeight: FontWeight.w700, color: l.fg)),
              if (hasPlanB) const TextSpan(text: '\n플랜 B도 같이 준비해 뒀어요.'),
            ]),
            style: const TextStyle(fontSize: 12.5, height: 1.38),
          ),
        ),
      ),
    );
  }
}

/// F8 플랜 B로 바꾼 뒤 맨 위: 고깔이가 안심시킨다
class _SwitchedTalk extends StatelessWidget {
  final Choice choice;
  final bool reopened; // 바꾼 곳으로 내비를 열었다
  const _SwitchedTalk({required this.choice, required this.reopened});

  @override
  Widget build(BuildContext context) {
    final kind = choice.kindLabel.isNotEmpty ? choice.kindLabel : choice.label;
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 6, 16, 0),
      child: GokkalTalk(
        gap: 6,
        gokkal: const Gokkal(mood: GokkalMood.cheer, size: 92),
        bubble: Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Bubble(
            radius: 24,
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 14),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(keepAll('괜찮아요, 플랜 B로\n바꿨어요!'), style: jua(21, height: 1.25)),
              const SizedBox(height: 5),
              Text.rich(
                TextSpan(children: [
                  TextSpan(text: '$kind · '),
                  TextSpan(
                      text: extraMin(choice.extraMin),
                      style: const TextStyle(fontWeight: FontWeight.w700, color: AppColors.coneDeep)),
                  if (reopened) const TextSpan(text: '\n내비를 다시 열었어요'),
                ]),
                style: const TextStyle(fontSize: 13, color: AppColors.sub, height: 1.4),
              ),
            ]),
          ),
        ),
      ),
    );
  }
}

/// 아래 고정 영역 맨 위 한 줄: 귀가 마감과 알림
class _DeadlineLine extends StatelessWidget {
  final DeadlineInfo? deadline;
  final bool tooLate; // 마감이 도착하기도 전에 지난다
  final bool alarmOn;
  final int leadMin;
  const _DeadlineLine(
      {required this.deadline, required this.tooLate, required this.alarmOn, required this.leadMin});

  @override
  Widget build(BuildContext context) {
    final leave = deadline?.leaveBy;
    return Padding(
      padding: const EdgeInsets.only(bottom: 10, left: 2),
      child: Row(children: [
        const Ico(AppIcon.moon, size: 17, color: AppColors.ink),
        const SizedBox(width: 6),
        Expanded(
          child: leave == null
              ? const Text('귀가 마감을 계산하지 못했어요', style: TextStyle(fontSize: 13.5, color: AppColors.sub))
              : tooLate
                  ? Text(keepAll('도착하기 전에 귀가 마감(${hhmm(leave)})이 지나요'),
                      style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: AppColors.caution))
                  : Text.rich(
                      TextSpan(children: [
                        const TextSpan(text: '귀가 마감 '),
                        TextSpan(text: hhmm(leave), style: const TextStyle(fontWeight: FontWeight.w800)),
                        const TextSpan(text: '까지 출발'),
                      ]),
                      style: const TextStyle(fontSize: 13.5, fontFeatures: tabular),
                    ),
        ),
        if (alarmOn)
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            decoration: BoxDecoration(color: AppColors.mint, borderRadius: BorderRadius.circular(12)),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              const Ico(AppIcon.bell, size: 14, color: AppColors.brand),
              const SizedBox(width: 4),
              Text('$leadMin분 전 알림',
                  style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppColors.brand)),
            ]),
          ),
      ]),
    );
  }
}

/// F9 귀가 마감 카드 (짙은 초록 + 달): 마감 시각, 기준, 알림 켜기·끄기와 몇 분 전에 알릴지
class _NightCard extends StatelessWidget {
  final DeadlineInfo? deadline;
  final bool tooLate; // 마감이 도착하기도 전에 지난다
  final bool switched;
  final AlarmPlan? alarm;
  final String? note;
  final int leadMin;
  final ValueChanged<bool> onToggle;
  final ValueChanged<int> onLead;
  const _NightCard({
    required this.deadline,
    required this.tooLate,
    required this.switched,
    required this.alarm,
    required this.note,
    required this.leadMin,
    required this.onToggle,
    required this.onLead,
  });

  static const _moon = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 70">'
      '<path d="M70 14a15 15 0 1 0 14 20a12 12 0 0 1-14-20z" fill="#FFD44D"/>'
      '<circle cx="38" cy="16" r="2" fill="#FFD44D"/><circle cx="52" cy="40" r="1.6" fill="#FFD44D"/>'
      '<circle cx="20" cy="34" r="1.4" fill="#FFD44D"/></svg>';

  @override
  Widget build(BuildContext context) {
    final d = deadline;
    final leave = d?.leaveBy;
    final a = alarm;
    final sub = a != null
        ? '${hhmm(a.at)}에 알려요${note == null ? '' : ' · $note'}'
        : tooLate
            ? '도착하기 전에 마감이 지나 맞출 수 없어요'
            : (note ?? '꺼져 있어요');
    final basis = [
      if (leave != null && d?.basis != null) d!.basis!,
      if (tooLate) '그날 안에 차를 찾지 못할 수 있어요',
      if (switched && leave != null) '바꾼 주차장으로 다시 계산했어요',
      ...?d?.notes, // 마감을 모르면 그 까닭. d.text에도 같은 말이 들어 있어 같이 쓰지 않는다
    ].join(' · ');
    return Container(
      margin: const EdgeInsets.fromLTRB(16, 10, 16, 0),
      padding: const EdgeInsets.fromLTRB(16, 15, 16, 12),
      decoration: BoxDecoration(color: AppColors.night, borderRadius: BorderRadius.circular(26)),
      child: Stack(clipBehavior: Clip.none, children: [
        Positioned(right: -6, top: -7, child: SvgPicture.string(_moon, width: 96, height: 70, excludeFromSemantics: true)),
        Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text('귀가 마감',
              style: TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppColors.nightLabel)),
          const SizedBox(height: 4),
          Text(
            d?.open ?? false
                ? '언제 출발해도\n차를 찾을 수 있어요'
                : leave == null
                    ? '귀가 마감을\n계산하지 못했어요'
                    : tooLate
                        ? '도착하기 전에\n마감(${hhmm(leave)})이 지나요'
                        : '${hhmm(leave)}까지 출발하면\n차를 찾을 수 있어요',
            style: jua(22, color: Colors.white, height: 1.25),
          ),
          if (basis.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 3),
              child: Text(keepAll(basis), style: const TextStyle(fontSize: 12.5, color: AppColors.nightSub, height: 1.4)),
            ),
          Container(
            margin: const EdgeInsets.only(top: 11),
            padding: const EdgeInsets.only(top: 9),
            decoration: const BoxDecoration(border: Border(top: BorderSide(color: AppColors.nightLine))),
            child: Row(children: [
              const Ico(AppIcon.bell, size: 22, color: AppColors.moon),
              const SizedBox(width: 9),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text('마감 $leadMin분 전 알림',
                      style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: Colors.white)),
                  Text(keepAll(sub),
                      style: const TextStyle(fontSize: 12.5, color: AppColors.nightSub, fontFeatures: tabular)),
                ]),
              ),
              PopupMenuButton<int>(
                tooltip: '알림 시간 바꾸기',
                icon: const Ico(AppIcon.clock, size: 20, color: AppColors.nightSub),
                initialValue: leadMin,
                onSelected: onLead,
                itemBuilder: (_) => [for (final m in alarmLeadChoices) PopupMenuItem(value: m, child: Text('$m분 전'))],
              ),
              Switch(
                key: const Key('alarm-switch'),
                value: a != null,
                onChanged: leave != null && !tooLate ? onToggle : null,
                activeThumbColor: AppColors.night,
                activeTrackColor: AppColors.moon,
                inactiveThumbColor: AppColors.nightSub,
                inactiveTrackColor: AppColors.nightLine,
                trackOutlineColor: const WidgetStatePropertyAll(Colors.transparent),
              ),
            ]),
          ),
        ]),
      ]),
    );
  }
}
