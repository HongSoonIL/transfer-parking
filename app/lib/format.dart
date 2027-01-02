/// 화면 숫자 형식. 주차 관련 문구에 확률·퍼센트를 쓰지 않는다.
library;

String hm(int? minutes) {
  if (minutes == null) return '-';
  if (minutes < 60) return '$minutes분';
  return '${minutes ~/ 60}시간 ${(minutes % 60).toString().padLeft(2, '0')}분';
}

/// 고른 시간처럼 딱 떨어지는 길이: '3시간', '3시간 30분', '30분'
String duration(int minutes) {
  final h = minutes ~/ 60, m = minutes % 60;
  return [if (h > 0) '$h시간', if (m > 0 || h == 0) '$m분'].join(' ');
}

String won(int? amount) {
  if (amount == null) return '-';
  final s = amount.abs().toString();
  final b = StringBuffer(amount < 0 ? '-' : '');
  for (var i = 0; i < s.length; i++) {
    if (i > 0 && (s.length - i) % 3 == 0) b.write(',');
    b.write(s[i]);
  }
  return '$b원';
}

/// 왕복 비용. 아는 요금이 하나도 없으면(시외버스만 타는 '대중교통만') 0원이라고 쓰지 않는다.
String costText(int? total, {required bool complete}) => total == 0 && !complete ? '요금 정보 없음' : won(total);

/// 비용 내역의 대중교통 칸. unknown은 요금을 몰라 빠진 것: '5,300원 + 시외버스 요금'
String fareText(int fare, String unknown) =>
    unknown.isEmpty ? won(fare) : fare == 0 ? '요금 정보 없음' : '${won(fare)} + $unknown 요금';

String hhmm(DateTime? t) =>
    t == null ? '--:--' : '${t.hour.toString().padLeft(2, '0')}:${t.minute.toString().padLeft(2, '0')}';

const _weekdays = ['월', '화', '수', '목', '금', '토', '일'];

/// '11월 20일(목) 08:00'
String dateTimeLabel(DateTime t) => '${t.month}월 ${t.day}일(${_weekdays[t.weekday - 1]}) ${hhmm(t)}';

/// 같은 날이면 '오늘'/'내일'을 쓴다.
String relativeDateTime(DateTime t, DateTime now) {
  final d = DateTime(t.year, t.month, t.day).difference(DateTime(now.year, now.month, now.day)).inDays;
  if (d == 0) return '오늘 ${hhmm(t)}';
  if (d == 1) return '내일 ${hhmm(t)}';
  return dateTimeLabel(t);
}

String extraMin(int m) => m > 0 ? '+$m분' : '추가 시간 거의 없음';

/// '티맵' → '티맵으로', '네이버 지도' → '네이버 지도로' (받침이 없거나 ㄹ이면 '로')
String withRo(String word) {
  if (word.isEmpty) return word;
  final c = word.codeUnitAt(word.length - 1);
  if (c < 0xAC00 || c > 0xD7A3) return '$word로';
  final jong = (c - 0xAC00) % 28;
  return jong == 0 || jong == 8 ? '$word로' : '$word으로';
}

/// 검색 화면 인사
String greeting(DateTime now) => switch (now.hour) {
      >= 5 && < 11 => '좋은 아침이에요',
      >= 11 && < 17 => '좋은 오후예요',
      >= 17 && < 22 => '좋은 저녁이에요',
      _ => '늦은 시간이에요',
    };

/// 한국어 문장을 낱말 단위로만 줄바꿈한다 (CSS word-break: keep-all). 낱말 안 글자 사이에 WORD JOINER를 넣는다.
/// 화면에 보이는 글자는 그대로라 긴 안내 문장에만 쓴다 (테스트에서 문구로 찾는 곳에는 쓰지 않는다).
String keepAll(String s) => s.split(' ').map((w) => w.runes.map(String.fromCharCode).join('\u2060')).join(' ');
