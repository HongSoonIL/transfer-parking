import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../route_legs.dart';
import '../ui/icons.dart';
import '../ui/kit.dart';
import '../ui/route_line.dart';
import '../ui/theme.dart';

/// F4 비교 기준 상세: '자가용으로 끝까지'와 '대중교통만'을 눌렀을 때 경로 상세(F6)와 같은 노선도로 보여준다.
/// 자가용으로 끝까지: 운전 → 도착지 주차장(P) → 도보, 주차장 요금·운영시간, 플랜 B(도착지 다른 주차장).
/// 대중교통만: 출발 → 노선별 구간 → 도착 (주차하지 않아 플랜 B가 없다).
class BaselineScreen extends StatelessWidget {
  final BaselineInfo baseline;
  final BaselineRoute route;
  final PlanResult result;
  const BaselineScreen({super.key, required this.baseline, required this.route, required this.result});

  @override
  Widget build(BuildContext context) {
    final b = baseline;
    final r = route;
    final legs = baselineLegs(r);
    final lot = r.lot;
    final c = r.cost;
    final d = r.deadline;
    final drive = b.kind == 'drive_through';
    final summary = AppCard(
      child: Row(children: [
        Expanded(child: _Number(label: '총 걸리는 시간', value: hm(b.totalMin))),
        Expanded(
          child: _Number(label: '왕복 비용', value: won(c.total), note: c.complete ? null : '+ 주차비 미상'),
        ),
      ]),
    );
    final rail = AppCard(
      padding: const EdgeInsets.fromLTRB(10, 15, 14, 3),
      child: RouteRail(
        legs: legs,
        departAt: r.departAt,
        arriveAt: r.arriveAt,
        originLabel: result.originLabel,
        destLabel: result.destLabel,
        drive: r.drive,
        lot: lot,
        parkAtDest: true,
      ),
    );
    final b2 = r.planB;
    return Scaffold(
      appBar: AppBar(
        title: Row(children: [
          Flexible(child: Text(b.label, overflow: TextOverflow.ellipsis)),
          LineBadges(legs: legs),
        ]),
      ),
      body: ListView(
        padding: const EdgeInsets.only(bottom: 24),
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 0),
            child: Text(
              keepAll('비교 기준이에요. ${hhmm(r.departAt)} 출발 → ${hhmm(r.arriveAt)} 도착'),
              style: const TextStyle(fontSize: 13, color: AppColors.sub, fontFeatures: tabular),
            ),
          ),
          summary,
          rail,
          if (drive)
            SecCard(title: '도착지 주차장', children: [
              if (lot == null)
                Text(keepAll('도착지 근처 주차장 정보가 없어 도착지까지 운전하는 것으로 계산했어요.'))
              else ...[
                Text(lot.name, style: jua(19)),
                Kv('요금', lot.feeText),
                Kv('운영시간', lot.hoursText),
                if (lot.capacity != null || lot.lotType != null)
                  Kv('규모', [if (lot.capacity != null) '${lot.capacity}면', ?lot.lotType].join(' · ')),
                Kv('도착지까지', '도보 ${lot.walkM}m · ${lot.walkMin.round()}분'),
                if (d?.leaveBy != null) Kv('귀가 마감', '${hhmm(d!.leaveBy)}까지 출발 (${d.basis ?? '운영 종료 기준'})'),
                Kv('데이터 기준일', lot.referenceDate ?? '알 수 없음', muted: true),
                const Padding(
                  padding: EdgeInsets.only(top: 8),
                  child: Text('요금·운영시간은 현장 안내와 다를 수 있어요.', style: TextStyle(fontSize: 12, color: AppColors.faint)),
                ),
              ],
            ]),
          if (drive && lot != null)
            SecCard(title: '플랜 B · 자리 없으면', children: [
              if (b2 == null)
                Text(keepAll('도착지 근처에 다른 주차장 정보가 없어요.'))
              else ...[
                Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  const Padding(
                      padding: EdgeInsets.only(top: 1), child: Ico(AppIcon.planB, size: 18, color: AppColors.coneDeep)),
                  const SizedBox(width: 6),
                  Expanded(child: Text(b2.label, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700))),
                ]),
                if (b2.parkingStatus != null) ...[
                  const SizedBox(height: 6),
                  Align(alignment: Alignment.centerLeft, child: StatusChip(b2.parkingStatus!)),
                ],
                Kv('추가 시간', extraMin(b2.extraMin)),
                if (b2.lot != null) ...[
                  Kv('요금', b2.lot!.feeText),
                  Kv('운영시간', b2.lot!.hoursText),
                ],
              ],
            ]),
          SecCard(title: '왕복 비용', children: [
            if (drive) ...[
              Kv('유류비', won(c.fuel)),
              if (c.toll > 0) Kv('통행료', won(c.toll)),
              Kv('주차비', c.parking == null ? '요금 정보 없음' : '${won(c.parking)} (${c.parkingBasisLabel})'),
            ] else
              Kv('대중교통', won(c.transit)),
          ]),
          if (r.warnings.isNotEmpty)
            SecCard(title: '확인할 점', children: [
              for (final w in r.warnings)
                InfoRow(icon: AppIcon.warning, bg: AppColors.coneSoft, fg: AppColors.caution, text: Text(w)),
            ]),
        ],
      ),
    );
  }
}

class _Number extends StatelessWidget {
  final String label;
  final String value;
  final String? note;
  const _Number({required this.label, required this.value, this.note});

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.faint)),
        FittedBox(fit: BoxFit.scaleDown, alignment: Alignment.centerLeft, child: Text(value, style: jua(28, height: 1.15))),
        if (note != null) Text(note!, style: const TextStyle(fontSize: 11.5, color: AppColors.sub)),
      ]);
}
