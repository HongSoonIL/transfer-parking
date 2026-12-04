import 'package:flutter_svg/flutter_svg.dart';
import 'package:material_ui/material_ui.dart';

/// UI 최종안의 선 아이콘 (24 그리드, 둥근 끝). 색은 그릴 때 정한다.
enum AppIcon {
  back('<path d="M15 5l-7 7 7 7"/>', 2.2),
  settings('<circle cx="12" cy="12" r="8.6" stroke-width="2.6" stroke-dasharray="3.38 3.38"/>'
      '<circle cx="12" cy="12" r="6.3"/><circle cx="12" cy="12" r="2.3"/>', 1.8),
  locate('<circle cx="12" cy="12" r="6"/><path d="M12 2.5V6M12 18v3.5M2.5 12H6M18 12h3.5"/><path d="M12 12h.01"/>'),
  pin('<path d="M12 21s-6.5-6-6.5-11a6.5 6.5 0 0 1 13 0c0 5-6.5 11-6.5 11z"/><circle cx="12" cy="10" r="2.3"/>', 2.1),
  swap('<path d="M8 4.5v15M8 19.5l-3-3M8 19.5l3-3M16 19.5v-15M16 4.5l-3 3M16 4.5l3 3"/>'),
  clock('<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>', 1.9),
  home('<path d="M4 11l8-7 8 7"/><path d="M6.5 9.5V19h11V9.5"/><path d="M10 19v-5h4v5"/>', 1.9),
  car('<path d="M5 11l1.6-4.2A2 2 0 0 1 8.5 5.5h7a2 2 0 0 1 1.9 1.3L19 11"/><rect x="3" y="11" width="18" height="6.5" rx="2"/>'
      '<path d="M6.5 17.5v2M17.5 17.5v2"/><path d="M7 14.2h.01M17 14.2h.01"/>', 1.9),
  transit('<rect x="6" y="3" width="12" height="14" rx="3"/><path d="M6 11h12"/><path d="M9.5 14h.01M14.5 14h.01"/>'
      '<path d="M8.5 17l-2 3.5M15.5 17l2 3.5"/>'),
  chevronRight('<path d="M9 5l7 7-7 7"/>'),
  chevronDown('<path d="M6 9l6 6 6-6"/>'),
  search('<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4 4"/>', 2.4),
  bolt('<path d="M13 3L5 13.5h6L10 21l8-10.5h-6z"/>'),
  won('<circle cx="12" cy="12" r="8.5"/><path d="M8 9l1.6 6 2.4-6 2.4 6L16 9M7.5 12h9"/>', 1.9),
  warning('<path d="M12 4l9 15.5H3z"/><path d="M12 10v4.5M12 17.2h.01"/>', 2.1),
  noEntry('<circle cx="12" cy="12" r="8.5"/><path d="M8 12h8"/>', 2.1),
  check('<circle cx="12" cy="12" r="8.5"/><path d="M8 12.2l2.8 2.8L16 9.5"/>', 2.1),
  info('<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 8h.01"/>', 2),
  planB('<path d="M6 20.5V4"/><path d="M6 15c0-4.5 3-6.5 7-6.5h4.5"/><path d="M14.5 5.5l3 3-3 3"/>'),
  moon('<path d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5z"/>'),
  walk('<circle cx="13" cy="4.6" r="1.7"/>'
      '<path d="M12.5 8.5l-3 2.2v3.3M12.5 8.5l1.3 4.3 3.2 1.7M13.6 12.8L12 16.5l-3 4M14.2 15l1.6 5.5"/>'),
  bell('<path d="M6 17v-6a6 6 0 0 1 12 0v6l1.5 2h-15z"/><path d="M10 21.5h4"/>', 2.1),
  navigate('<path d="M12 3l7 17-7-4-7 4z"/>', 2.2),
  close('<path d="M7 7l10 10M17 7L7 17"/>', 2.2),
  cloudOff('<path d="M7.5 18h9a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 9.3 4.4 4.4 0 0 0 7.5 18z"/><path d="M4 4l16 16"/>');

  const AppIcon(this.body, [this.stroke = 2]);
  final String body;
  final double stroke;

  String get svg => '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#000" '
      'stroke-width="$stroke" stroke-linecap="round" stroke-linejoin="round">$body</svg>';
}

/// 선 아이콘. 색을 안 주면 IconTheme 색을 쓴다.
class Ico extends StatelessWidget {
  final AppIcon icon;
  final double size;
  final Color? color;
  final String? semanticLabel;
  const Ico(this.icon, {super.key, this.size = 20, this.color, this.semanticLabel});

  @override
  Widget build(BuildContext context) {
    final c = color ?? IconTheme.of(context).color ?? const Color(0xFF15302A);
    return SvgPicture.string(
      icon.svg,
      width: size,
      height: size,
      colorFilter: ColorFilter.mode(c, BlendMode.srcIn),
      semanticsLabel: semanticLabel,
      excludeFromSemantics: semanticLabel == null,
    );
  }
}
