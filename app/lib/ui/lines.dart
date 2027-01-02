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

/// 버스 종류를 모를 때 (TMAP 보조 경로 등). 서울 간선과 같은 파랑.
const busColor = Color(0xFF3D5BAB);
const _otherColor = Color(0xFF6B7F99);

/// 버스 색: 서울(간선 파랑 · 지선 초록 · 순환 노랑 · 마을 연두)과
/// 경기(일반 초록 · 좌석 하늘 · 마을 노랑), 직행좌석·광역·M버스는 빨강, 시외·고속버스는 보라.
/// 키는 서버 engine/buses.py의 bus_type.
const busColors = {
  'seoul_trunk': Color(0xFF3D5BAB),
  'seoul_branch': Color(0xFF53B332),
  'seoul_circular': Color(0xFFF2B70A),
  'seoul_village': Color(0xFF8DC63F),
  'gyeonggi_village': Color(0xFFF5C400),
  'city': Color(0xFF16A06A),
  'seat': Color(0xFF2B9FDC),
  'express': Color(0xFFE60012),
  'intercity': Color(0xFF7048B6),
};

/// 기차 색: KTX·SRT 남색, ITX-청춘 초록, 새마을·마음 벽돌색, 무궁화·누리로 갈색
Color _trainColor(String name) {
  if (name.startsWith('ITX-청춘')) return const Color(0xFF1B9160);
  if (name.startsWith('KTX') || name.startsWith('SRT')) return const Color(0xFF23408E);
  if (name.startsWith('ITX') || name.startsWith('새마을')) return const Color(0xFFB4472E);
  return const Color(0xFF8A5A2B);
}

/// 노선 선 색. 버스는 종류(busType), 기차는 열차 이름으로 고른다.
Color lineColor(String kind, String name, [String busType = '']) {
  if (kind == 'bus' || name.startsWith('버스')) return busColors[busType] ?? busColor;
  if (kind == 'train') return _trainColor(name);
  return _lineColors[name] ?? _otherColor;
}

Color lineInk(String kind, String name, [String busType = '']) {
  final known = _lineInks[name];
  if (known != null) return known;
  final hsl = HSLColor.fromColor(lineColor(kind, name, busType));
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
  final String busType;
  const LineBadge({super.key, required this.kind, required this.name, this.busType = ''});

  @override
  Widget build(BuildContext context) {
    final bg = lineColor(kind, name, busType);
    final fg = bg.computeLuminance() > 0.4 ? AppColors.ink : Colors.white;
    return Container(
      margin: const EdgeInsets.only(left: 5),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2.5),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)),
      child: Text(lineBadgeText(name),
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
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
