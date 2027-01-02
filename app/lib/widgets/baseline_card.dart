import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../route_legs.dart';
import '../ui/icons.dart';
import '../ui/kit.dart';
import '../ui/route_line.dart';
import '../ui/theme.dart';

/// '자가용으로 끝까지'·'대중교통만'을 환승 경로 카드와 같은 크기로 보여준다 (F3·F4).
/// 대중교통만이 가장 빨라 1순위로 올릴 때와, 보여줄 환승 경로가 없어 두 경로를 안내할 때 쓴다.
class BaselineCard extends StatelessWidget {
  final BaselineInfo baseline;
  final int scaleMin; // 노선도 띠의 눈금 (같은 화면의 카드끼리 같다)
  final int? rank; // 순위 표시. 없으면 자동차·전철 그림
  final List<String> wins; // '더 빨라요' · '더 저렴해요'
  final VoidCallback? onTap; // 경로 상세
  const BaselineCard({
    super.key,
    required this.baseline,
    required this.scaleMin,
    this.rank,
    this.wins = const [],
    this.onTap,
  });

  bool get _drives => baseline.kind == 'drive_through';

  @override
  Widget build(BuildContext context) {
    final b = baseline;
    final r = b.route;
    final found = b.ok && b.totalMin != null;
    return AppCard(
      onTap: onTap,
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(
          width: double.infinity,
          child: Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 8,
            runSpacing: 6,
            children: [
              Row(mainAxisSize: MainAxisSize.min, children: [
                if (rank != null) RankDisc(rank!) else _KindDisc(_drives ? AppIcon.car : AppIcon.transit),
                const SizedBox(width: 8),
                Flexible(
                  child: Text(_drives ? '자가용으로 끝까지' : '대중교통만 이용',
                      maxLines: 1, overflow: TextOverflow.ellipsis, style: jua(19)),
                ),
              ]),
              if (r != null) LineBadges(legs: baselineLegs(r)),
            ],
          ),
        ),
        if (!found)
          Padding(
            padding: const EdgeInsets.only(top: 8),
            child: Text(
                keepAll(_drives
                    ? '자동차 경로를 찾지 못했어요.'
                    : b.noRide
                        ? '막차가 끊겨 탈 수 있는 전철과 버스가 없어요.'
                        : '대중교통 경로를 찾지 못했어요.'),
                style: const TextStyle(fontSize: 14.5, color: AppColors.sub)),
          )
        else ...[
          if (wins.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(top: 9),
              child: Wrap(spacing: 6, runSpacing: 4, children: [for (final w in wins) _Win(w)]),
            ),
          const SizedBox(height: 10),
          TimeAndCost(
            totalMin: b.totalMin,
            cost: costText(b.cost, complete: b.costComplete),
            note: r?.cost.missingLabel ?? '',
          ),
          if (r != null) ..._route(r),
        ],
      ]),
    );
  }

  List<Widget> _route(BaselineRoute r) {
    final legs = baselineLegs(r);
    final lot = r.lot, b = r.planB, d = r.deadline;
    final changes = legs.rides.length - 1;
    final how = _drives
        ? (lot == null ? '' : ' · 주차장에서 도착지까지 도보 ${lot.walkMin.round()}분')
        : (legs.rides.isEmpty ? '' : changes == 0 ? ' · 갈아타지 않아요' : ' · 갈아타기 $changes번');
    return [
      const SizedBox(height: 14),
      RouteStrip(legs: legs, scaleMin: scaleMin),
      Padding(
        padding: const EdgeInsets.only(top: 7, bottom: 4),
        child: Text(keepAll('${hhmm(r.departAt)} 출발 → ${hhmm(r.arriveAt)} 도착$how'),
            style: const TextStyle(fontSize: 12.5, color: AppColors.sub, fontFeatures: tabular)),
      ),
      if (_drives && lot == null)
        const InfoRow(icon: AppIcon.pin, text: Text('도착지 근처 주차장 정보가 없어요')),
      if (lot != null) ...[
        InfoRow(icon: AppIcon.pin, text: Text('도착지 주차장 · ${keepAll(lot.name)}')),
        InfoRow(
          icon: AppIcon.planB,
          text: Text('플랜 B · ${keepAll(b == null ? '근처에 다른 주차장 정보가 없어요' : b.lot?.name ?? b.label)}'),
          em: b == null ? null : extraMin(b.extraMin),
        ),
      ],
      if (d?.leaveBy != null) DeadlineRow(d!, arriveAt: r.arriveAt),
      for (final w in r.warnings) WarningRow(w),
      if (onTap != null)
        const Padding(
          padding: EdgeInsets.only(top: 12),
          child: Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            Text('경로 자세히 보기', style: TextStyle(fontSize: 13.5, fontWeight: FontWeight.w700, color: AppColors.brand)),
            SizedBox(width: 2),
            Ico(AppIcon.chevronRight, size: 16, color: AppColors.brand),
          ]),
        ),
    ];
  }
}

/// 순위 동그라미 (1위는 고깔 주황)
class RankDisc extends StatelessWidget {
  final int rank;
  const RankDisc(this.rank, {super.key});

  @override
  Widget build(BuildContext context) => Container(
        width: 26,
        height: 26,
        alignment: Alignment.center,
        decoration: BoxDecoration(color: rank == 1 ? AppColors.cone : AppColors.tint, shape: BoxShape.circle),
        child: Text('$rank', style: jua(15, color: rank == 1 ? Colors.white : AppColors.ink, height: 1.1)),
      );
}

class _KindDisc extends StatelessWidget {
  final AppIcon icon;
  const _KindDisc(this.icon);

  @override
  Widget build(BuildContext context) => Container(
        width: 34,
        height: 34,
        alignment: Alignment.center,
        decoration: const BoxDecoration(color: AppColors.mint, shape: BoxShape.circle),
        child: Ico(icon, size: 19, color: AppColors.brand),
      );
}

class _Win extends StatelessWidget {
  final String text;
  const _Win(this.text);

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
        decoration: BoxDecoration(color: AppColors.mint, borderRadius: BorderRadius.circular(12)),
        child: Text(text, style: const TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: AppColors.brand)),
      );
}
