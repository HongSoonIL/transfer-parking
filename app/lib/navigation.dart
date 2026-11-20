import 'dart:io' show Platform;

import 'package:url_launcher/url_launcher.dart';

import 'config.dart';

/// F7 운전 안내 연결: 고른 주차장 좌표로 외부 내비를 부른다. 앱이 없으면 스토어로 보낸다.
/// 카카오내비는 URL Scheme이 없어 SDK가 필요하다 (PRD 리스크: 마일스톤 뒤쪽).
class NavTarget {
  final String name;
  final double lat;
  final double lng;
  const NavTarget(this.name, this.lat, this.lng);
}

Uri navUri(String app, NavTarget t) {
  final name = Uri.encodeComponent(t.name);
  switch (app) {
    case 'tmap':
      // TMAP 길안내 (목적지만 지정하면 현재 위치에서 출발). 파라미터는 실기기에서 확인 필요.
      return Uri.parse('tmap://route?rGoName=$name&rGoX=${t.lng}&rGoY=${t.lat}');
    case 'naver':
      return Uri.parse('nmap://route/car?dlat=${t.lat}&dlng=${t.lng}&dname=$name&appname=${AppConfig.appId}');
  }
  throw ArgumentError('알 수 없는 내비: $app');
}

const _android = {'tmap': 'com.skt.tmap.ku', 'naver': 'com.nhn.android.nmap'};
const _ios = {'tmap': '431589174', 'naver': '311867728'};

Uri storeUri(String app) => Platform.isIOS
    ? Uri.parse('https://apps.apple.com/kr/app/id${_ios[app]}')
    : Uri.parse('market://details?id=${_android[app]}');

/// 내비를 열면 true. 앱이 없어 스토어로 보냈으면 false.
Future<bool> openNavigation(String app, NavTarget t) async {
  try {
    if (await launchUrl(navUri(app, t), mode: LaunchMode.externalApplication)) return true;
  } catch (_) {
    // 앱이 없으면 플랫폼에 따라 예외가 난다
  }
  final store = storeUri(app);
  try {
    if (await launchUrl(store, mode: LaunchMode.externalApplication)) return false;
  } catch (_) {}
  await launchUrl(Uri.parse('https://play.google.com/store/apps/details?id=${_android[app]}'),
      mode: LaunchMode.externalApplication);
  return false;
}
