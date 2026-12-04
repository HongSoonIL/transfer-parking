import 'package:flutter_svg/flutter_svg.dart';
import 'package:material_ui/material_ui.dart';

/// 고깔이 표정·자세
enum GokkalMood {
  calm, // 앱 이름 옆, 불러오는 중
  wave, // 검색 화면 인사
  happy, // 도움말
  worried, // 자리가 없을 수 있을 때
  cheer, // 플랜 B로 바꿨을 때
}

const _armStyle = 'fill="none" stroke="#DD5F08" stroke-width="6" stroke-linecap="round"';
const _armsDown = '<path d="M43 80 Q33 82 30 90" $_armStyle/><path d="M77 80 Q87 82 90 90" $_armStyle/>';
const _body = '<rect x="20" y="93" width="80" height="17" rx="8.5" fill="#DD5F08"/>'
    '<path d="M38 96 L52 27 Q60 11 68 27 L82 96 Z" fill="#FF7A1A" stroke="#FF7A1A" stroke-width="7" stroke-linejoin="round"/>'
    '<path d="M45.6 44 L74.4 44 L77.6 59 L42.4 59 Z" fill="#FFF7EC"/>';
const _cheeks = '<circle cx="46.5" cy="81" r="3" fill="#FFB27A"/><circle cx="73.5" cy="81" r="3" fill="#FFB27A"/>';
const _eyes = '<circle cx="53" cy="75" r="3" fill="#15302A"/><circle cx="67" cy="75" r="3" fill="#15302A"/>';
const _smile = '<path d="M55.5 81 Q60 86 64.5 81" fill="none" stroke="#15302A" stroke-width="2.4" stroke-linecap="round"/>';
const _joy = '<path d="M49.5 76 Q53 71 56.5 76" fill="none" stroke="#15302A" stroke-width="2.6" stroke-linecap="round"/>'
    '<path d="M63.5 76 Q67 71 70.5 76" fill="none" stroke="#15302A" stroke-width="2.6" stroke-linecap="round"/>'
    '<path d="M55 81 Q60 88 65 81 Z" fill="#15302A" stroke="#15302A" stroke-width="2" stroke-linejoin="round"/>';
const _worry = '<path d="M47.5 68.5 L55.5 70.5 M72.5 68.5 L64.5 70.5" stroke="#15302A" stroke-width="2.4" stroke-linecap="round"/>'
    '<path d="M56 84 Q60 80 64 84" fill="none" stroke="#15302A" stroke-width="2.4" stroke-linecap="round"/>'
    '<path d="M88 44 Q93 52 88 55 Q83 52 88 44 Z" fill="#7EC3F2"/>';

String _svg(String inner) => '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">$inner</svg>';

final _art = {
  GokkalMood.calm: _svg('$_armsDown$_body$_eyes$_smile$_cheeks'),
  GokkalMood.wave: _svg('<path d="M43 76 Q31 72 28 58" $_armStyle/><path d="M77 80 Q88 82 91 90" $_armStyle/>'
      '$_body$_eyes$_smile$_cheeks'),
  GokkalMood.happy: _svg('$_armsDown$_body$_joy$_cheeks'),
  GokkalMood.worried: _svg('<path d="M43 78 Q34 76 33 66" $_armStyle/><path d="M77 78 Q86 76 87 66" $_armStyle/>'
      '$_body$_eyes$_worry$_cheeks'),
  GokkalMood.cheer: _svg('<path d="M43 80 Q33 82 30 90" $_armStyle/><path d="M77 74 L98 62" $_armStyle/>'
      '$_body$_joy$_cheeks'),
};

/// 길동무 캐릭터 고깔이 (그림은 디자인 최종안 SVG 그대로)
class Gokkal extends StatelessWidget {
  final GokkalMood mood;
  final double size;
  const Gokkal({super.key, this.mood = GokkalMood.calm, this.size = 52});

  @override
  Widget build(BuildContext context) =>
      SvgPicture.string(_art[mood]!, width: size, height: size, excludeFromSemantics: true);
}
