import 'dart:math' as math;

import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import 'icons.dart';
import 'theme.dart';

/// 흰 카드 (모서리 26, 선 대신 옅은 면)
class AppCard extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final EdgeInsetsGeometry margin;
  final Color color;
  final VoidCallback? onTap;
  const AppCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(16),
    this.margin = const EdgeInsets.fromLTRB(16, 10, 16, 0),
    this.color = Colors.white,
    this.onTap,
  });

  @override
  Widget build(BuildContext context) => Padding(
        padding: margin,
        child: Material(
          color: color,
          borderRadius: BorderRadius.circular(26),
          clipBehavior: Clip.antiAlias,
          child: InkWell(onTap: onTap, child: Padding(padding: padding, child: child)),
        ),
      );
}

enum TailSide { left, bottom }

/// 말풍선. 꼬리는 왼쪽 아래(고깔이 쪽) 또는 아래.
class Bubble extends StatelessWidget {
  final Widget child;
  final Color color;
  final TailSide tail;
  final double tailOffset;
  final EdgeInsetsGeometry padding;
  final double radius;
  const Bubble({
    super.key,
    required this.child,
    this.color = Colors.white,
    this.tail = TailSide.left,
    this.tailOffset = 14,
    this.padding = const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
    this.radius = 20,
  });

  @override
  Widget build(BuildContext context) {
    final tailBox = Transform.rotate(
      angle: math.pi / 4,
      child: Container(
          width: 14, height: 14, decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(3))),
    );
    return Stack(clipBehavior: Clip.none, children: [
      if (tail == TailSide.left)
        Positioned(left: -5, bottom: tailOffset, child: tailBox)
      else
        Positioned(left: tailOffset, bottom: -5, child: tailBox),
      Container(
        padding: padding,
        decoration: BoxDecoration(color: color, borderRadius: BorderRadius.circular(radius)),
        child: child,
      ),
    ]);
  }
}

/// 주차 상태 3단계의 색과 모양 (색 대신 모양으로도 구분)
({Color bg, Color fg, AppIcon icon}) statusLook(String level) => switch (level) {
      'relaxed' => (bg: AppColors.mint, fg: AppColors.brand, icon: AppIcon.check),
      'crowded' => (bg: AppColors.crowdedSoft, fg: AppColors.crowded, icon: AppIcon.noEntry),
      _ => (bg: AppColors.coneSoft, fg: AppColors.caution, icon: AppIcon.warning),
    };

/// 카드 안 한 줄 (아이콘 + 글 + 옅은 덧말)
class InfoRow extends StatelessWidget {
  final AppIcon icon;
  final Widget text;
  final String? em;
  final Color bg;
  final Color fg;
  const InfoRow({
    super.key,
    required this.icon,
    required this.text,
    this.em,
    this.bg = AppColors.soft,
    this.fg = AppColors.ink,
  });

  factory InfoRow.status(ParkingStatusInfo s) {
    final l = statusLook(s.level);
    return InfoRow(
      icon: l.icon,
      bg: l.bg,
      fg: l.fg,
      text: Text(s.text, style: const TextStyle(fontWeight: FontWeight.w700)),
    );
  }

  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(top: 6),
        constraints: const BoxConstraints(minHeight: 38),
        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 8),
        decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(14)),
        child: Row(children: [
          Ico(icon, size: 17, color: fg),
          const SizedBox(width: 8),
          Flexible(
            child: DefaultTextStyle.merge(
              style: TextStyle(fontSize: 13.5, color: fg),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              child: text,
            ),
          ),
          if (em != null) ...[
            const SizedBox(width: 6),
            Text(em!, style: const TextStyle(fontSize: 12.5, color: AppColors.sub, fontFeatures: tabular)),
          ],
        ]),
      );
}

/// 경고 한 줄 (주황 삼각형). 문장이 잘리지 않게 줄 수를 넉넉히 준다.
class WarningRow extends StatelessWidget {
  final String text;
  const WarningRow(this.text, {super.key});

  @override
  Widget build(BuildContext context) => InfoRow(
      icon: AppIcon.warning, bg: AppColors.coneSoft, fg: AppColors.caution, text: Text(keepAll(text), maxLines: 5));
}

/// 카드의 귀가 마감 한 줄 (마감 시각을 아는 것만). 마감이 도착하기도 전에 지나면 주황색으로 그렇다고 알린다.
class DeadlineRow extends StatelessWidget {
  final DeadlineInfo deadline;
  final DateTime arriveAt;
  const DeadlineRow(this.deadline, {super.key, required this.arriveAt});

  @override
  Widget build(BuildContext context) {
    final at = hhmm(deadline.leaveBy);
    final basis = deadline.limitedBy == 'last_train' ? '막차 기준' : '주차장 종료 기준';
    if (deadline.passesBefore(arriveAt)) {
      return InfoRow(
        icon: AppIcon.moon,
        bg: AppColors.coneSoft,
        fg: AppColors.caution,
        text: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(keepAll('도착하기 전에 귀가 마감($at)이 지나요'), style: const TextStyle(fontWeight: FontWeight.w700)),
          Text(keepAll('$basis · 그날 안에 차를 찾지 못할 수 있어요'), maxLines: 3, style: const TextStyle(fontSize: 12.5)),
        ]),
      );
    }
    return InfoRow(
      icon: AppIcon.moon,
      text: Text.rich(TextSpan(children: [
        const TextSpan(text: '귀가 · '),
        TextSpan(text: at, style: const TextStyle(fontWeight: FontWeight.w700, fontFeatures: tabular)),
        TextSpan(text: '\u2060${keepAll('까지 출발하세요')}'), // 시각과 '까지'도 나누지 않는다
      ])),
      em: basis,
    );
  }
}

/// 카드의 큰 숫자 두 칸: '총 걸리는 시간 1시간 12분' · '왕복 비용 12,300원'
class TimeAndCost extends StatelessWidget {
  final int? totalMin;
  final String cost;
  final String note; // 비용 아래 작은 글자 ('주차비 별도'). 없으면 빈 글자
  const TimeAndCost({super.key, required this.totalMin, required this.cost, this.note = ''});

  @override
  Widget build(BuildContext context) => Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(child: _BigNumber(label: '총 걸리는 시간', value: hm(totalMin))),
        const SizedBox(width: 12), // 좁은 화면이나 큰 글자에서도 두 숫자가 붙지 않게
        Expanded(child: _BigNumber(label: '왕복 비용', value: cost, note: note)),
      ]);
}

class _BigNumber extends StatelessWidget {
  final String label;
  final String value;
  final String note;
  const _BigNumber({required this.label, required this.value, this.note = ''});

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.faint)),
        FittedBox(
          fit: BoxFit.scaleDown,
          alignment: Alignment.centerLeft,
          child: Text(value, style: jua(28, height: 1.15)),
        ),
        if (note.isNotEmpty) Text(note, style: const TextStyle(fontSize: 11.5, color: AppColors.sub)),
      ]);
}

/// 주차 상태 알약 (상세 화면)
class StatusChip extends StatelessWidget {
  final ParkingStatusInfo status;
  const StatusChip(this.status, {super.key});

  @override
  Widget build(BuildContext context) {
    final l = statusLook(status.level);
    return Container(
      padding: const EdgeInsets.fromLTRB(7, 4, 10, 4),
      decoration: BoxDecoration(color: l.bg, borderRadius: BorderRadius.circular(12)),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        Ico(l.icon, size: 15, color: l.fg),
        const SizedBox(width: 4),
        Flexible(
          child: Text(status.text, style: TextStyle(fontSize: 12.5, fontWeight: FontWeight.w700, color: l.fg)),
        ),
      ]),
    );
  }
}

/// 제목이 있는 흰 카드 (상세 화면 칸)
class SecCard extends StatelessWidget {
  final String title;
  final List<Widget> children;
  final Key? titleKey;
  const SecCard({super.key, required this.title, required this.children, this.titleKey});

  @override
  Widget build(BuildContext context) => AppCard(
        padding: const EdgeInsets.fromLTRB(16, 15, 16, 15),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title,
              key: titleKey,
              style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700, color: AppColors.faint)),
          const SizedBox(height: 5),
          ...children,
        ]),
      );
}

/// 이름 · 값 한 줄
class Kv extends StatelessWidget {
  final String k;
  final String v;
  final bool muted;
  final Key? valueKey;
  const Kv(this.k, this.v, {super.key, this.muted = false, this.valueKey});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 6),
        child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          SizedBox(width: 84, child: Text(k, style: const TextStyle(fontSize: 13.5, color: AppColors.sub))),
          Expanded(
            child: Text(v,
                key: valueKey,
                style: TextStyle(
                  fontSize: 13.5,
                  fontWeight: muted ? FontWeight.w500 : FontWeight.w600,
                  color: muted ? AppColors.sub : AppColors.ink,
                  fontFeatures: tabular,
                )),
          ),
        ]),
      );
}

/// 화면의 주 버튼 (알약, 58)
class PrimaryButton extends StatelessWidget {
  final String label;
  final AppIcon icon;
  final VoidCallback? onPressed;
  const PrimaryButton({super.key, required this.label, required this.icon, this.onPressed});

  @override
  Widget build(BuildContext context) => FilledButton(
        onPressed: onPressed,
        style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(58), textStyle: jua(19)),
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          Ico(icon, size: 21, color: Colors.white),
          const SizedBox(width: 8),
          Flexible(child: FittedBox(fit: BoxFit.scaleDown, child: Text(label))), // 좁으면 자르지 않고 줄인다
        ]),
      );
}

/// 보조 버튼 (흰 알약, 46)
class SecondaryButton extends StatelessWidget {
  final String label;
  final VoidCallback? onPressed;
  final bool busy;
  const SecondaryButton({super.key, required this.label, this.onPressed, this.busy = false});

  @override
  Widget build(BuildContext context) => OutlinedButton(
        onPressed: onPressed,
        style: OutlinedButton.styleFrom(minimumSize: const Size.fromHeight(46)),
        child: Row(mainAxisAlignment: MainAxisAlignment.center, children: [
          if (busy) ...[
            const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
            const SizedBox(width: 8),
          ],
          Flexible(child: FittedBox(fit: BoxFit.scaleDown, child: Text(label))),
        ]),
      );
}

/// 카드 안 칸 나누기 점선 (1.5, #DCE7E1)
class DashedDivider extends StatelessWidget {
  const DashedDivider({super.key});

  @override
  Widget build(BuildContext context) =>
      const SizedBox(height: 1.5, width: double.infinity, child: CustomPaint(painter: _DashPainter()));
}

class _DashPainter extends CustomPainter {
  const _DashPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final p = Paint()
      ..color = AppColors.line
      ..strokeWidth = size.height;
    for (var x = 0.0; x < size.width; x += 7) {
      canvas.drawLine(Offset(x, size.height / 2), Offset(math.min(x + 4, size.width), size.height / 2), p);
    }
  }

  @override
  bool shouldRepaint(_DashPainter old) => false;
}

/// 고깔이 + 말풍선 한 쌍 (말풍선 꼬리가 고깔이 쪽)
class GokkalTalk extends StatelessWidget {
  final Widget gokkal;
  final Widget bubble;
  final double gap;
  const GokkalTalk({super.key, required this.gokkal, required this.bubble, this.gap = 10});

  @override
  Widget build(BuildContext context) => Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
        gokkal,
        SizedBox(width: gap),
        Flexible(child: bubble),
      ]);
}

/// 화면 아래 고정 영역 (흰 면, 위쪽 모서리 28)
class BottomPanel extends StatelessWidget {
  final List<Widget> children;
  const BottomPanel({super.key, required this.children});

  @override
  Widget build(BuildContext context) => Container(
        decoration: const BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.vertical(top: Radius.circular(28)),
        ),
        child: SafeArea(
          top: false,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
            child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
          ),
        ),
      );
}
