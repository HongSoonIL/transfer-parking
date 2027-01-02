import 'package:flutter_naver_map/flutter_naver_map.dart';
import 'package:material_ui/material_ui.dart';

import '../config.dart';
import '../ui/theme.dart';

class MapPin {
  final String id;
  final String caption;
  final double lat;
  final double lng;
  final Color color;
  const MapPin(this.id, this.caption, this.lat, this.lng, this.color);
}

/// F6 지도: 주차장 · 역 · 플랜 B 주차장. NAVER_MAP_CLIENT_ID가 없으면 안내만 보여준다.
class RouteMap extends StatelessWidget {
  final List<MapPin> pins;
  final double height;
  const RouteMap({super.key, required this.pins, this.height = 220});

  @override
  Widget build(BuildContext context) {
    if (!AppConfig.hasNaverMap) {
      return Container(
        height: height,
        alignment: Alignment.center,
        padding: const EdgeInsets.fromLTRB(16, 16, 16, 48),
        color: const Color(0xFFE4EFE8),
        child: const Text('지도를 보려면 NAVER_MAP_CLIENT_ID를 넣어 빌드해 주세요.\n(app/README.md 참고)',
            textAlign: TextAlign.center, style: TextStyle(color: AppColors.sub, fontSize: 13)),
      );
    }
    final points = [for (final p in pins) NLatLng(p.lat, p.lng)];
    final center = NLatLngBounds.from(points).center;
    return SizedBox(
      height: height,
      child: NaverMap(
        options: NaverMapViewOptions(
          initialCameraPosition: NCameraPosition(target: center, zoom: 15),
          scaleBarEnable: false,
        ),
        onMapReady: (c) async {
          await c.addOverlayAll({
            for (final p in pins)
              NMarker(
                id: p.id,
                position: NLatLng(p.lat, p.lng),
                // 색은 더해져서 섞인다. 기본 마커(초록)에 쓰면 남색이 하늘색, 주황이 노랑이 되어 검은 핀에 입힌다
                icon: const NOverlayImage.fromAssetImage('assets/pin.png'),
                size: const Size(30, 40),
                iconTintColor: p.color,
                caption: NOverlayCaption(text: p.caption),
              ),
          });
          if (points.length > 1) {
            // 아래는 시간·비용 알약에 핀 이름이 가리지 않게 더 비운다
            await c.updateCamera(NCameraUpdate.fitBounds(NLatLngBounds.from(points),
                padding: const EdgeInsets.fromLTRB(48, 48, 48, 64)));
          }
        },
      ),
    );
  }
}
