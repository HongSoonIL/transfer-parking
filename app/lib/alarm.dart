/// F9 귀가 마감 알림: 마감 시각 N분 전(기본 30분, 설정에서 변경) 로컬 알림.
///
/// 알림은 하나만 둔다. 플랜 B로 바꾸면(F8) 바뀐 마감으로 다시 맞춘다.
/// 서버 시각은 한국 시간이라 알림도 Asia/Seoul 기준으로 예약한다 (기기 시간대와 상관없이).
library;

import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/data/latest.dart' as tzdata;
import 'package:timezone/timezone.dart' as tz;

import 'format.dart';

const alarmLeadChoices = [10, 20, 30, 45, 60];

/// 맞출 알림 한 건
class AlarmPlan {
  final DateTime at; // 알림 시각
  final DateTime leaveBy; // 귀가 마감
  final int leadMin;
  final String title;
  final String body;
  const AlarmPlan({required this.at, required this.leaveBy, required this.leadMin, required this.title, required this.body});
}

/// 귀가 마감 → 알림. 마감이 지났거나 알림 시각이 이미 지났으면, 마감이 도착(arriveAt)하기도 전에 지나면 null.
AlarmPlan? deadlineAlarm({
  required DateTime leaveBy,
  required int leadMin,
  required DateTime now,
  required String carAt,
  required String destLabel,
  DateTime? arriveAt,
  String? basis,
}) {
  final at = leaveBy.subtract(Duration(minutes: leadMin));
  if (!at.isAfter(now) || (arriveAt != null && !leaveBy.isAfter(arriveAt))) return null;
  return AlarmPlan(
    at: at,
    leaveBy: leaveBy,
    leadMin: leadMin,
    title: '귀가 마감 ${hhmm(leaveBy)} · $leadMin분 남았어요',
    body: '$carAt에 둔 차를 찾으려면 ${hhmm(leaveBy)}까지 $destLabel에서 출발하세요'
        '${basis == null ? '' : ' ($basis)'}',
  );
}

/// 알림을 맞추지 못한 이유를 화면에 보여줄 문구로.
String alarmSkipReason(DateTime? leaveBy, int leadMin, DateTime now, {DateTime? arriveAt}) {
  if (leaveBy == null) return '귀가 마감을 계산하지 못해 알림을 맞출 수 없어요';
  if (!leaveBy.isAfter(now)) return '귀가 마감이 이미 지났어요';
  if (arriveAt != null && !leaveBy.isAfter(arriveAt)) return '도착하기 전에 귀가 마감이 지나 알림을 맞추지 않았어요';
  return '마감까지 $leadMin분이 안 남아 알림을 맞추지 않았어요';
}

class AlarmResult {
  final bool scheduled;
  final bool exact; // false면 안드로이드가 최대 1시간 늦게 알릴 수 있다 (Android 12부터, 절전 중이면 더)
  final String? reason;
  const AlarmResult(this.scheduled, {this.exact = true, this.reason});
}

abstract class DeadlineAlarms {
  /// askExact: 정확한 알람 권한이 없으면 기기 설정 화면을 열어 묻는다 (Android)
  Future<AlarmResult> schedule(AlarmPlan plan, {bool askExact = true});
  Future<void> cancel();
}

/// flutter_local_notifications로 예약하는 실제 구현
class LocalDeadlineAlarms implements DeadlineAlarms {
  static const _id = 9001;
  final _plugin = FlutterLocalNotificationsPlugin();
  tz.Location? _seoul;

  Future<void> _init() async {
    if (_seoul != null) return;
    tzdata.initializeTimeZones();
    _seoul = tz.getLocation('Asia/Seoul');
    await _plugin.initialize(
      settings: const InitializationSettings(
        android: AndroidInitializationSettings('@drawable/ic_stat_gokkal'),
        iOS: DarwinInitializationSettings(
            requestAlertPermission: false, requestBadgePermission: false, requestSoundPermission: false),
      ),
    );
  }

  @override
  Future<AlarmResult> schedule(AlarmPlan p, {bool askExact = true}) async {
    await _init();
    final android = _plugin.resolvePlatformSpecificImplementation<AndroidFlutterLocalNotificationsPlugin>();
    final ios = _plugin.resolvePlatformSpecificImplementation<IOSFlutterLocalNotificationsPlugin>();
    final granted = await android?.requestNotificationsPermission() ??
        await ios?.requestPermissions(alert: true, sound: true) ??
        true;
    if (!granted) return const AlarmResult(false, reason: '알림 권한이 없어요. 기기 설정에서 알림을 켜 주세요');
    var exact = await android?.canScheduleExactNotifications() ?? true;
    if (!exact && askExact) {
      // 정확한 알람 권한 화면을 연다. 허용하지 않으면 정확하지 않은 알림으로 맞춘다.
      exact = await android?.requestExactAlarmsPermission() ?? false;
    }
    final t = p.at;
    await _plugin.zonedSchedule(
      id: _id,
      scheduledDate: tz.TZDateTime(_seoul!, t.year, t.month, t.day, t.hour, t.minute),
      notificationDetails: const NotificationDetails(
        android: AndroidNotificationDetails('return_deadline', '귀가 마감 알림',
            channelDescription: '주차한 차를 찾을 수 있는 마지막 출발 시각 전에 알려요',
            importance: Importance.high, priority: Priority.high),
        iOS: DarwinNotificationDetails(),
      ),
      androidScheduleMode: exact ? AndroidScheduleMode.exactAllowWhileIdle : AndroidScheduleMode.inexactAllowWhileIdle,
      title: p.title,
      body: p.body,
    );
    return AlarmResult(true, exact: exact);
  }

  @override
  Future<void> cancel() async {
    await _init();
    await _plugin.cancel(id: _id);
  }
}
