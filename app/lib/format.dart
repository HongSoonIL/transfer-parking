/// 화면 숫자 형식. 주차 관련 문구에 확률·퍼센트를 쓰지 않는다.
library;

String hm(int? minutes) {
  if (minutes == null) return '-';
  if (minutes < 60) return '$minutes분';
  return '${minutes ~/ 60}시간 ${(minutes % 60).toString().padLeft(2, '0')}분';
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
