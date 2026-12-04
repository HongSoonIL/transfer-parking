import 'package:material_ui/material_ui.dart';

import 'theme.dart';

/// 노선 선 색. 수도권 전철 노선 색을 쓰고, 경의중앙선은 최종안처럼 조금 진하게 (#77C4A3 → #4FAE88).
const _lineColors = {
  '1호선': Color(0xFF0052A4),
  '2호선': Color(0xFF00A84D),
  '3호선': Color(0xFFEF7C1C),
  '4호선': Color(0xFF00A5DE),
  '5호선': Color(0xFF996CAC),
  '6호선': Color(0xFFCD7C2F),
  '7호선': Color(0xFF747F00),
  '8호선': Color(0xFFE6186C),
  '9호선': Color(0xFFBDB092),
  'GTX-A': Color(0xFF9A6292),
  '경의중앙선': Color(0xFF4FAE88),
  '수인분당선': Color(0xFFF5A200),
  '신분당선': Color(0xFFD4003B),
  '공항철도': Color(0xFF0090D2),
  '경춘선': Color(0xFF0C8E72),
  '서해선': Color(0xFF8FC31F),
  '경강선': Color(0xFF003DA5),
  '우이신설선': Color(0xFFB0CE18),
  '신림선': Color(0xFF6789CA),
  '김포골드라인': Color(0xFFAD8605),
  '의정부경전철': Color(0xFFFDA600),
  '에버라인': Color(0xFF509F22),
  '인천1호선': Color(0xFF7CA8D5),
  '인천2호선': Color(0xFFED8B00),
};

/// 노선 글자 색 (선 색보다 한 단계 어둡게). 최종안에 있는 값은 그대로 쓴다.
const _lineInks = {
  '4호선': Color(0xFF007FAE),
  'GTX-A': Color(0xFF7B4A74),
  '경의중앙선': Color(0xFF2E7D5F),
};

/// 버스는 종류(간선·지선·광역)를 몰라서 한 색으로 그린다
const busColor = Color(0xFF3D5BAB);
const _otherColor = Color(0xFF6B7F99);

Color lineColor(String kind, String name) {
  if (kind == 'bus' || name.startsWith('버스')) return busColor;
  return _lineColors[name] ?? _otherColor;
}

Color lineInk(String kind, String name) {
  final known = _lineInks[name];
  if (known != null) return known;
  final hsl = HSLColor.fromColor(lineColor(kind, name));
  return hsl.withLightness((hsl.lightness * 0.78).clamp(0.0, 0.4)).toColor();
}

/// 배지 글자: '4호선' → '4', '경의중앙선' → '경의중앙', 'GTX-A'는 그대로
String lineBadgeText(String name) {
  final m = RegExp(r'^(\D*?)(\d+)호선$').firstMatch(name);
  if (m != null) return '${m.group(1)}${m.group(2)}';
  if (name.endsWith('선') && name.length > 2) return name.substring(0, name.length - 1);
  return name;
}

/// 노선 배지 (알약 모양, 노선 색 바탕)
class LineBadge extends StatelessWidget {
  final String kind;
  final String name;
  const LineBadge({super.key, required this.kind, required this.name});

  @override
  Widget build(BuildContext context) {
    final bg = lineColor(kind, name);
    final fg = bg.computeLuminance() > 0.4 ? AppColors.ink : Colors.white;
    return Container(
      margin: const EdgeInsets.only(left: 5),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2.5),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)),
      child: Text(lineBadgeText(name),
          style: TextStyle(
              fontFamily: kPretendard,
              color: fg,
              fontSize: 11.5,
              fontWeight: FontWeight.w800,
              height: 1.25,
              letterSpacing: 0)),
    );
  }
}
