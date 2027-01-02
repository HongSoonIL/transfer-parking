/// 서버 응답 모델 (server/api/serialize.py와 짝).
/// 시각은 서버가 한국 시간 'YYYY-MM-DDTHH:MM'으로 준다.
library;

import 'format.dart';

DateTime? _dt(Object? v) => v == null ? null : DateTime.parse(v as String);
int? _int(Object? v) => v == null ? null : (v as num).round();
double _d(Object? v) => (v as num).toDouble();
List<String> _strs(Object? v) => (v as List? ?? const []).cast<String>();
Map<String, dynamic>? _map(Object? v) => v as Map<String, dynamic>?;

// 환승 지점 이름의 끝말 (server/engine/models.py의 hub_label과 짝)
const _placeWords = ['역', '정류장', '정류소', '터미널', '환승센터'];

/// 환승 지점의 화면 이름. 지금 서버는 '월롱역'·'신갈오거리 정류장'처럼 다 붙여 주고, 예전 서버는 전철역 이름만 준다 ('월롱').
/// '서울역'에 '역'을 한 번 더 붙이지 않는다.
String placeLabel(String name) => _placeWords.any(name.endsWith) ? name : '$name역';

class Place {
  final String name;
  final String address;
  final double lat;
  final double lng;
  final String kind; // station | place | current | coord

  const Place({required this.name, required this.lat, required this.lng, this.address = '', this.kind = 'place'});

  factory Place.fromJson(Map<String, dynamic> j) => Place(
        name: j['name'] as String,
        address: j['address'] as String? ?? '',
        lat: _d(j['lat']),
        lng: _d(j['lng']),
        kind: j['kind'] as String? ?? 'place',
      );

  Map<String, dynamic> toPlanJson() => {'label': name, 'lat': lat, 'lng': lng};
}

class PlacesResult {
  final List<Place> items;
  final String? notice;
  PlacesResult(this.items, this.notice);

  factory PlacesResult.fromJson(Map<String, dynamic> j) => PlacesResult(
        (j['items'] as List).map((e) => Place.fromJson(e as Map<String, dynamic>)).toList(),
        j['notice'] as String?,
      );
}

class LotInfo {
  final String lotId;
  final String name;
  final double lat;
  final double lng;
  final int? capacity;
  final String? lotType;
  final bool isTransferLot;
  final int walkM;
  final double walkMin;
  final String feeText;
  final String hoursText;
  final String? referenceDate;

  LotInfo.fromJson(Map<String, dynamic> j)
      : lotId = j['lot_id'] as String,
        name = j['name'] as String,
        lat = _d(j['lat']),
        lng = _d(j['lng']),
        capacity = _int(j['capacity']),
        lotType = j['lot_type'] as String?,
        isTransferLot = j['is_transfer_lot'] as bool? ?? false,
        walkM = _int(j['walk_m']) ?? 0,
        walkMin = (j['walk_min'] as num? ?? 0).toDouble(),
        feeText = j['fee_text'] as String? ?? '요금 정보 없음',
        hoursText = j['hours_text'] as String? ?? '운영시간 정보 없음',
        referenceDate = j['reference_date'] as String?;
}

/// 차를 대고 갈아타는 곳 (전철역 · 기차역 · 광역버스 정류장 · 시외·고속버스 터미널)
class StationInfo {
  final String name;
  final String label; // 화면 이름: '월롱역', '신갈오거리 정류장'
  final String kind; // subway | rail | bus_stop | terminal
  final List<String> lines; // 전철 노선, 열차 종류, 버스 번호
  final double lat;
  final double lng;

  StationInfo.fromJson(Map<String, dynamic> j)
      : name = j['name'] as String,
        label = j['label'] as String? ?? placeLabel(j['name'] as String),
        kind = j['kind'] as String? ?? 'subway',
        lines = _strs(j['lines']),
        lat = _d(j['lat']),
        lng = _d(j['lng']);

  bool get isBus => kind == 'bus_stop' || kind == 'terminal';

  /// '주차장에서 ○○까지 도보 3분'의 ○○: 역 · 정류장 · 터미널
  String get spot => _placeWords.firstWhere(label.endsWith, orElse: () => isBus ? '정류장' : '역');
}

class DeadlineInfo {
  final DateTime? leaveBy;
  final DateTime? lastTrain;
  final DateTime? lotClose;
  final String limitedBy; // last_train | lot_close | none | open
  final String? basis;
  final String text;
  final List<String> notes;

  DeadlineInfo.fromJson(Map<String, dynamic> j)
      : leaveBy = _dt(j['leave_by']),
        lastTrain = _dt(j['last_train']),
        lotClose = _dt(j['lot_close']),
        limitedBy = j['limited_by'] as String? ?? 'none',
        basis = j['basis'] as String?,
        text = j['text'] as String? ?? '',
        notes = _strs(j['notes']);

  /// 마감을 모르는 것이 아니라 없다 (24시간 주차장에 두고 운전해서 돌아온다)
  bool get open => limitedBy == 'open';

  /// 도착하기도 전에 지나는 마감인지. 저녁에 나서면 그럴 수 있다 (주차장이 일찍 닫거나 돌아오는 막차가 이를 때).
  /// 이미 지난 시각까지 출발하라고 안내하지 않으려고 본다.
  bool passesBefore(DateTime arriveAt) => leaveBy != null && !leaveBy!.isAfter(arriveAt);

  /// 표에 적는 마감: '21:45까지 출발' · '14:20 · 도착하기 전에 지나요'
  String leaveText(DateTime arriveAt) =>
      '${hhmm(leaveBy)}${passesBefore(arriveAt) ? ' · 도착하기 전에 지나요' : '까지 출발'}';

  static DeadlineInfo? maybe(Object? v) => v == null ? null : DeadlineInfo.fromJson(v as Map<String, dynamic>);
}

/// 주차 상태 문구 3단계 (여유·주의·혼잡). 확률·퍼센트 없이 문구와 근거만 온다.
class ParkingStatusInfo {
  final String level; // relaxed | caution | crowded
  final String label;
  final String text;
  final String basis;
  final bool live; // 서울 실시간으로 판단

  ParkingStatusInfo.fromJson(Map<String, dynamic> j)
      : level = j['level'] as String,
        label = j['label'] as String? ?? '',
        text = j['text'] as String,
        basis = j['basis'] as String? ?? '',
        live = j['live'] as bool? ?? false;

  static ParkingStatusInfo? maybe(Object? v) =>
      v == null ? null : ParkingStatusInfo.fromJson(v as Map<String, dynamic>);
}

class PlanBInfo {
  final String kind; // same_station | next_station | drive_through (lot이 있으면 도착지 주차장)
  final String kindLabel;
  final String label;
  final int extraMin;
  final LotInfo? lot;
  final StationInfo? station;
  final DeadlineInfo? deadline;
  final ParkingStatusInfo? parkingStatus;

  PlanBInfo.fromJson(Map<String, dynamic> j)
      : kind = j['kind'] as String,
        kindLabel = j['kind_label'] as String? ?? '',
        label = j['label'] as String,
        extraMin = _int(j['extra_min']) ?? 0,
        lot = _map(j['lot']) == null ? null : LotInfo.fromJson(_map(j['lot'])!),
        station = _map(j['station']) == null ? null : StationInfo.fromJson(_map(j['station'])!),
        deadline = DeadlineInfo.maybe(j['deadline']),
        parkingStatus = ParkingStatusInfo.maybe(j['parking_status']);
}

class CostInfo {
  final int total;
  final bool complete;
  final String missingLabel; // 몰라서 합계에서 뺀 것: '주차비 별도', '시외버스 요금 별도'. 다 알면 빈 글자
  final int fuel;
  final int toll;
  final int? parking;
  final String parkingBasisLabel;
  final int transit;
  final String transitUnknown; // 요금을 몰라 transit에서 빠진 것: '시외버스' · '대중교통' · '기차'. 다 알면 빈 글자

  CostInfo.fromJson(Map<String, dynamic> j)
      : total = _int(j['total'])!,
        complete = j['complete'] as bool,
        missingLabel = j['missing_label'] as String? ?? (j['complete'] as bool ? '' : '주차비 별도'),
        fuel = _int(j['fuel'])!,
        toll = _int(j['toll'])!,
        parking = _int(j['parking']),
        parkingBasisLabel = j['parking_basis_label'] as String? ?? '',
        transit = _int(j['transit'])!,
        transitUnknown = j['transit_unknown'] as String? ?? '';
}

class TimelineLeg {
  final String kind; // drive | park_walk | transit
  final String title;
  final int minutes;
  final String detail;

  TimelineLeg.fromJson(Map<String, dynamic> j)
      : kind = j['kind'] as String,
        title = j['title'] as String,
        minutes = _int(j['minutes'])!,
        detail = j['detail'] as String? ?? '';
}

class DriveInfo {
  final int distanceM;
  final int minutes;
  final int toll;

  DriveInfo.fromJson(Map<String, dynamic> j)
      : distanceM = _int(j['distance_m']) ?? 0,
        minutes = _int(j['minutes']) ?? 0,
        toll = _int(j['toll']) ?? 0;

  static DriveInfo? maybe(Object? v) => v == null ? null : DriveInfo.fromJson(v as Map<String, dynamic>);
}

/// 대중교통 한 구간. name은 지하철이면 표준 노선 이름('4호선', 'GTX-A'), 버스면 '버스 900', 기차면 'KTX-산천 606'.
class TransitStep {
  final String kind; // walk | subway | bus | train | other
  final int minutes;
  final int? waitMin; // 타기 전 대기 (minutes에는 들어 있지 않다). 예전 서버는 주지 않는다
  final DateTime? startAt; // 이 구간을 시작하는 시각 (걷거나 기다리기 시작하는 때). 예전 서버는 주지 않는다
  final String name;
  final String start;
  final String end;
  /// 버스 색 구분 (server engine/buses.py): seoul_trunk · seoul_branch · seoul_circular · seoul_village ·
  /// gyeonggi_village · city · seat · express · intercity. 모르면 빈 글자.
  final String busType;
  final String? departAt; // 기차가 떠나는 시각 'HH:MM'
  final String? arriveAt; // 기차가 닿는 시각 'HH:MM'

  TransitStep.fromJson(Map<String, dynamic> j)
      : kind = j['kind'] as String? ?? 'other',
        minutes = _int(j['minutes']) ?? 0,
        waitMin = _int(j['wait_min']),
        startAt = _dt(j['start_at']),
        name = j['name'] as String? ?? '',
        start = j['start'] as String? ?? '',
        end = j['end'] as String? ?? '',
        busType = j['bus_type'] as String? ?? '',
        departAt = j['depart_at'] as String?,
        arriveAt = j['arrive_at'] as String?;
}

class TransitInfo {
  final int minutes;
  final int firstWaitMin;
  final String label;
  final List<TransitStep> steps;

  TransitInfo.fromJson(Map<String, dynamic> j)
      : minutes = _int(j['minutes']) ?? 0,
        firstWaitMin = _int(j['first_wait_min']) ?? 0,
        label = j['label'] as String? ?? '',
        steps = (j['steps'] as List? ?? const [])
            .map((e) => TransitStep.fromJson(e as Map<String, dynamic>))
            .toList();

  static TransitInfo? maybe(Object? v) => v == null ? null : TransitInfo.fromJson(v as Map<String, dynamic>);
}

class PlanOption {
  final int rank;
  final StationInfo station;
  final int totalMin;
  final DateTime departAt;
  final DateTime arriveAt;
  final CostInfo cost;
  final String routeLabel;
  final List<TimelineLeg> timeline;
  final DriveInfo? drive;
  final TransitInfo? transit; // 노선도(가로 띠·세로 노선도)에 쓴다
  final LotInfo lot;
  final PlanBInfo? planB;
  final DeadlineInfo? deadline;
  final ParkingStatusInfo? parkingStatus;
  final List<String> warnings;

  PlanOption.fromJson(Map<String, dynamic> j)
      : rank = _int(j['rank'])!,
        station = StationInfo.fromJson(_map(j['station'])!),
        totalMin = _int(j['total_min'])!,
        departAt = _dt(j['depart_at'])!,
        arriveAt = _dt(j['arrive_at'])!,
        cost = CostInfo.fromJson(_map(j['cost'])!),
        routeLabel = j['route_label'] as String? ?? '',
        timeline = (j['timeline'] as List).map((e) => TimelineLeg.fromJson(e as Map<String, dynamic>)).toList(),
        drive = DriveInfo.maybe(j['drive']),
        transit = TransitInfo.maybe(j['transit']),
        lot = LotInfo.fromJson(_map(j['lot'])!),
        planB = _map(j['plan_b']) == null ? null : PlanBInfo.fromJson(_map(j['plan_b'])!),
        deadline = DeadlineInfo.maybe(j['deadline']),
        parkingStatus = ParkingStatusInfo.maybe(j['parking_status']),
        warnings = _strs(j['warnings']);
}

class BaselineInfo {
  final String kind; // drive_through | transit_only
  final String label;
  final bool ok;
  final int? totalMin;
  final int? cost;
  final bool costComplete;
  final String detail;
  final bool noRide; // 대중교통만: 막차가 끊겨 탈 수 없다. 예전 서버는 주지 않는다
  final BaselineRoute? route; // 눌렀을 때 보여줄 경로 (계산하지 못했으면 null)

  BaselineInfo.fromJson(Map<String, dynamic> j)
      : kind = j['kind'] as String,
        label = j['label'] as String,
        ok = j['ok'] as bool? ?? false,
        totalMin = _int(j['total_min']),
        cost = _int(j['cost']),
        costComplete = j['cost_complete'] as bool? ?? false,
        detail = j['detail'] as String? ?? '',
        noRide = j['no_ride'] as bool? ?? false,
        route = _map(j['route']) == null ? null : BaselineRoute.fromJson(_map(j['route'])!);
}

/// 비교 기준의 경로 상세. 자가용으로 끝까지는 운전 → 도착지 주차장, 대중교통만은 구간들.
class BaselineRoute {
  final DateTime departAt;
  final DateTime arriveAt;
  final CostInfo cost;
  final List<TimelineLeg> timeline;
  final DriveInfo? drive;
  final TransitInfo? transit;
  final LotInfo? lot; // 자가용으로 끝까지의 도착지 주차장
  final DeadlineInfo? deadline;
  final PlanBInfo? planB; // 도착지 주차장이 차 있을 때 다른 주차장
  final List<String> warnings;

  BaselineRoute.fromJson(Map<String, dynamic> j)
      : departAt = _dt(j['depart_at'])!,
        arriveAt = _dt(j['arrive_at'])!,
        cost = CostInfo.fromJson(_map(j['cost'])!),
        timeline = (j['timeline'] as List? ?? const [])
            .map((e) => TimelineLeg.fromJson(e as Map<String, dynamic>))
            .toList(),
        drive = DriveInfo.maybe(j['drive']),
        transit = TransitInfo.maybe(j['transit']),
        lot = _map(j['lot']) == null ? null : LotInfo.fromJson(_map(j['lot'])!),
        deadline = DeadlineInfo.maybe(j['deadline']),
        planB = _map(j['plan_b']) == null ? null : PlanBInfo.fromJson(_map(j['plan_b'])!),
        warnings = _strs(j['warnings']);
}

class PlanResult {
  final String? planId; // POST /plans/{id}/replan에 쓴다 (서버 메모리 12시간)
  final String originLabel;
  final String destLabel;
  final double destLat;
  final double destLng;
  final DateTime departAt;
  final bool departNow;
  final DateTime? returnAt;
  final int? stayMin; // 도착지에서 머무는 시간(분)
  final String dayLabel;
  final String order;
  final String fuelText;
  final List<BaselineInfo> baselines;
  final List<PlanOption> options;
  final List<String> dominated;
  final List<String> noRide; // 막차가 끊겨 뺀 역
  final List<String> skipped;
  final bool quotaExceeded; // 대중교통 일일 한도(카카오·TMAP 모두)에 걸림
  final List<String> notices;

  PlanResult.fromJson(Map<String, dynamic> j)
      : planId = j['plan_id'] as String?,
        originLabel = _map(j['origin'])!['label'] as String,
        destLabel = _map(j['dest'])!['label'] as String,
        destLat = _d(_map(j['dest'])!['lat']),
        destLng = _d(_map(j['dest'])!['lng']),
        departAt = _dt(j['depart_at'])!,
        departNow = j['depart_now'] as bool? ?? false,
        returnAt = _dt(j['return_at']),
        stayMin = _int(j['stay_min']),
        dayLabel = j['day_label'] as String? ?? '',
        order = j['order'] as String? ?? 'fast',
        fuelText = _fuelText(_map(j['fuel'])!),
        baselines = (j['baselines'] as List).map((e) => BaselineInfo.fromJson(e as Map<String, dynamic>)).toList(),
        options = (j['options'] as List).map((e) => PlanOption.fromJson(e as Map<String, dynamic>)).toList(),
        dominated = _strs(j['dominated']),
        noRide = _strs(j['no_ride']),
        skipped = (j['skipped'] as List? ?? const [])
            .map((e) => '${placeLabel((e as Map)['station'] as String)} (${e['reason']})')
            .toList(),
        quotaExceeded = j['quota_exceeded'] as bool? ?? false,
        notices = _strs(j['notices']);

  static String _fuelText(Map<String, dynamic> f) =>
      '${f['region']} ${f['label']} ${won((f['price'] as num).round())}/L · 연비 ${(f['km_per_l'] as num).toStringAsFixed(1)}km/L';
}

/// 지금 안내 중인 곳. 처음엔 고른 후보의 대표 주차장, '자리 없어요'를 누르면 플랜 B로 바뀐다 (F8).
class Choice {
  final String kind; // planned | same_station | next_station | drive_through
  final String kindLabel; // '같은 역 다른 주차장' (처음 계획이면 빈 글자)
  final String label;
  final int extraMin; // 직전 주차장에서 옮겨 가는 추가 시간
  final LotInfo? lot; // 자가용으로 끝까지인데 도착지 주차장 정보가 없으면 null
  final StationInfo? station;
  final String? transitLabel;
  final DeadlineInfo? deadline;
  final ParkingStatusInfo? parkingStatus;
  final String navName;
  final double navLat;
  final double navLng;
  final PlanBInfo? planB; // 여기도 차 있을 때 갈 곳

  const Choice({
    required this.kind,
    required this.label,
    required this.navName,
    required this.navLat,
    required this.navLng,
    this.kindLabel = '',
    this.extraMin = 0,
    this.lot,
    this.station,
    this.transitLabel,
    this.deadline,
    this.parkingStatus,
    this.planB,
  });

  bool get switched => kind != 'planned';

  factory Choice.planned(PlanOption o) => Choice(
        kind: 'planned',
        label: o.lot.name,
        lot: o.lot,
        station: o.station,
        deadline: o.deadline,
        parkingStatus: o.parkingStatus,
        navName: o.lot.name,
        navLat: o.lot.lat,
        navLng: o.lot.lng,
        planB: o.planB,
      );

  /// 서버에 계획이 없을 때(서버 재시작 등) 처음 받은 플랜 B로 바꾼다. 그다음 플랜 B는 알 수 없다.
  factory Choice.fromPlanB(PlanBInfo b, PlanResult r) => Choice(
        kind: b.kind,
        kindLabel: b.kindLabel,
        label: b.label,
        extraMin: b.extraMin,
        lot: b.lot,
        station: b.station,
        deadline: b.deadline,
        parkingStatus: b.parkingStatus,
        navName: b.lot?.name ?? r.destLabel,
        navLat: b.lot?.lat ?? r.destLat,
        navLng: b.lot?.lng ?? r.destLng,
      );

  factory Choice.fromJson(Map<String, dynamic> j, PlanBInfo? planB) {
    final nav = _map(j['nav'])!;
    return Choice(
      kind: j['kind'] as String,
      kindLabel: j['kind_label'] as String? ?? '',
      label: j['label'] as String,
      extraMin: _int(j['extra_min']) ?? 0,
      lot: _map(j['lot']) == null ? null : LotInfo.fromJson(_map(j['lot'])!),
      station: _map(j['station']) == null ? null : StationInfo.fromJson(_map(j['station'])!),
      transitLabel: j['transit_label'] as String?,
      deadline: DeadlineInfo.maybe(j['deadline']),
      parkingStatus: ParkingStatusInfo.maybe(j['parking_status']),
      navName: nav['name'] as String,
      navLat: _d(nav['lat']),
      navLng: _d(nav['lng']),
      planB: planB,
    );
  }
}

/// POST /plans/{id}/replan 응답 (F8)
class ReplanResult {
  final bool found;
  final Choice? current;
  final String message;
  final List<String> fullLotIds;

  ReplanResult.fromJson(Map<String, dynamic> j)
      : found = j['found'] as bool? ?? false,
        current = _map(j['current']) == null
            ? null
            : Choice.fromJson(
                _map(j['current'])!, _map(j['plan_b']) == null ? null : PlanBInfo.fromJson(_map(j['plan_b'])!)),
        message = j['message'] as String? ?? '',
        fullLotIds = _strs(j['full_lot_ids']);
}
