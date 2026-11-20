import 'dart:io' show Platform;

import 'package:kakao_flutter_sdk_navi/kakao_flutter_sdk_navi.dart';
import 'package:url_launcher/url_launcher.dart';

import 'config.dart';

/// F7 운전 안내 연결: 고른 주차장 좌표로 외부 내비를 부른다. 앱이 없으면 스토어로 보낸다.
/// 티맵·네이버 지도는 URL Scheme, 카카오내비는 URL Scheme이 없어 카카오 SDK(NaviApi)로 부른다.
class NavTarget {
  final String name;
  final double lat;
  final double lng;
  const NavTarget(this.name, this.lat, this.lng);
}

/// URL Scheme으로 부르는 내비(티맵·네이버 지도). 카카오내비는 [KakaoNaviClient]를 쓴다.
Uri navUri(String app, NavTarget t) {
  final name = Uri.encodeComponent(t.name);
  switch (app) {
    case 'tmap':
      // TMAP 길안내 (목적지만 지정하면 현재 위치에서 출발). 파라미터는 실기기에서 확인 필요.
      return Uri.parse('tmap://route?rGoName=$name&rGoX=${t.lng}&rGoY=${t.lat}');
    case 'naver':
      return Uri.parse('nmap://route/car?dlat=${t.lat}&dlng=${t.lng}&dname=$name&appname=${AppConfig.appId}');
  }
  throw ArgumentError('URL Scheme으로 부르는 내비가 아니에요: $app');
}

/// 카카오내비 SDK 호출. 테스트에서 가짜로 바꿔 넣는다.
abstract class KakaoNaviClient {
  Future<bool> isInstalled();
  Future<void> navigate(NavTarget t);
}

class SdkKakaoNaviClient implements KakaoNaviClient {
  const SdkKakaoNaviClient();

  @override
  Future<bool> isInstalled() => NaviApi.instance.isKakaoNaviInstalled();

  @override
  Future<void> navigate(NavTarget t) => NaviApi.instance.navigate(
        destination: Location(name: t.name, x: '${t.lng}', y: '${t.lat}'),
        option: NaviOption(coordType: CoordType.wgs84),
      );
}

const _android = {'tmap': 'com.skt.tmap.ku', 'naver': 'com.nhn.android.nmap', 'kakao': 'com.locnall.KimGiSa'};
const _ios = {'tmap': '431589174', 'naver': '311867728', 'kakao': '417698849'};

Uri storeUri(String app) => Platform.isIOS
    ? Uri.parse('https://apps.apple.com/kr/app/id${_ios[app]}')
    : Uri.parse('market://details?id=${_android[app]}');

/// 내비를 열면 true. 앱이 없어 스토어로 보냈거나 열지 못했으면 false.
Future<bool> openNavigation(String app, NavTarget t, {KakaoNaviClient kakao = const SdkKakaoNaviClient()}) async {
  if (app == 'kakao') {
    try {
      if (await kakao.isInstalled()) {
        await kakao.navigate(t);
        return true;
      }
    } catch (_) {
      // 앱 키·플랫폼 등록이 안 됐거나 SDK 오류면 스토어 안내로 넘어간다
    }
  } else {
    try {
      if (await launchUrl(navUri(app, t), mode: LaunchMode.externalApplication)) return true;
    } catch (_) {
      // 앱이 없으면 플랫폼에 따라 예외가 난다
    }
  }
  await _openStore(app);
  return false;
}

Future<void> _openStore(String app) async {
  try {
    if (await launchUrl(storeUri(app), mode: LaunchMode.externalApplication)) return;
  } catch (_) {}
  try {
    await launchUrl(Uri.parse('https://play.google.com/store/apps/details?id=${_android[app]}'),
        mode: LaunchMode.externalApplication);
  } catch (_) {}
}
