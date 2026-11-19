/// 서버 응답 모델 (server/api/serialize.py와 짝).
/// 시각은 서버가 한국 시간 'YYYY-MM-DDTHH:MM'으로 준다.
library;

DateTime? _dt(Object? v) => v == null ? null : DateTime.parse(v as String);
int? _int(Object? v) => v == null ? null : (v as num).round();
double _d(Object? v) => (v as num).toDouble();
List<String> _strs(Object? v) => (v as List? ?? const []).cast<String>();
Map<String, dynamic>? _map(Object? v) => v as Map<String, dynamic>?;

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

class StationInfo {
  final String name;
  final List<String> lines;
  final double lat;
  final double lng;

  StationInfo.fromJson(Map<String, dynamic> j)
      : name = j['name'] as String,
        lines = _strs(j['lines']),
        lat = _d(j['lat']),
        lng = _d(j['lng']);
}

class DeadlineInfo {
  final DateTime? leaveBy;
  final DateTime? lastTrain;
  final DateTime? lotClose;
  final String limitedBy; // last_train | lot_close | none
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

  static DeadlineInfo? maybe(Object? v) => v == null ? null : DeadlineInfo.fromJson(v as Map<String, dynamic>);
}

class PlanBInfo {
  final String kind; // same_station | next_station | drive_through
  final String kindLabel;
  final String label;
  final int extraMin;
  final LotInfo? lot;
  final StationInfo? station;
  final DeadlineInfo? deadline;

  PlanBInfo.fromJson(Map<String, dynamic> j)
      : kind = j['kind'] as String,
        kindLabel = j['kind_label'] as String? ?? '',
        label = j['label'] as String,
        extraMin = _int(j['extra_min']) ?? 0,
        lot = _map(j['lot']) == null ? null : LotInfo.fromJson(_map(j['lot'])!),
        station = _map(j['station']) == null ? null : StationInfo.fromJson(_map(j['station'])!),
        deadline = DeadlineInfo.maybe(j['deadline']);
}

class CostInfo {
  final int total;
  final bool complete;
  final int fuel;
  final int toll;
  final int? parking;
  final String parkingBasisLabel;
  final int transit;

  CostInfo.fromJson(Map<String, dynamic> j)
      : total = _int(j['total'])!,
        complete = j['complete'] as bool,
        fuel = _int(j['fuel'])!,
        toll = _int(j['toll'])!,
        parking = _int(j['parking']),
        parkingBasisLabel = j['parking_basis_label'] as String? ?? '',
        transit = _int(j['transit'])!;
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

class PlanOption {
  final int rank;
  final StationInfo station;
  final int totalMin;
  final DateTime departAt;
  final DateTime arriveAt;
  final CostInfo cost;
  final String routeLabel;
  final List<TimelineLeg> timeline;
  final LotInfo lot;
  final PlanBInfo? planB;
  final DeadlineInfo? deadline;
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
        lot = LotInfo.fromJson(_map(j['lot'])!),
        planB = _map(j['plan_b']) == null ? null : PlanBInfo.fromJson(_map(j['plan_b'])!),
        deadline = DeadlineInfo.maybe(j['deadline']),
        warnings = _strs(j['warnings']);
}

class BaselineInfo {
  final String kind;
  final String label;
  final bool ok;
  final int? totalMin;
  final int? cost;
  final bool costComplete;
  final String detail;

  BaselineInfo.fromJson(Map<String, dynamic> j)
      : kind = j['kind'] as String,
        label = j['label'] as String,
        ok = j['ok'] as bool? ?? false,
        totalMin = _int(j['total_min']),
        cost = _int(j['cost']),
        costComplete = j['cost_complete'] as bool? ?? false,
        detail = j['detail'] as String? ?? '';
}

class PlanResult {
  final String originLabel;
  final String destLabel;
  final double destLat;
  final double destLng;
  final DateTime departAt;
  final bool departNow;
  final DateTime? returnAt;
  final String dayLabel;
  final String order;
  final String fuelText;
  final List<BaselineInfo> baselines;
  final List<PlanOption> options;
  final List<String> dominated;
  final List<String> skipped;

  PlanResult.fromJson(Map<String, dynamic> j)
      : originLabel = _map(j['origin'])!['label'] as String,
        destLabel = _map(j['dest'])!['label'] as String,
        destLat = _d(_map(j['dest'])!['lat']),
        destLng = _d(_map(j['dest'])!['lng']),
        departAt = _dt(j['depart_at'])!,
        departNow = j['depart_now'] as bool? ?? false,
        returnAt = _dt(j['return_at']),
        dayLabel = j['day_label'] as String? ?? '',
        order = j['order'] as String? ?? 'fast',
        fuelText = _fuelText(_map(j['fuel'])!),
        baselines = (j['baselines'] as List).map((e) => BaselineInfo.fromJson(e as Map<String, dynamic>)).toList(),
        options = (j['options'] as List).map((e) => PlanOption.fromJson(e as Map<String, dynamic>)).toList(),
        dominated = _strs(j['dominated']),
        skipped = (j['skipped'] as List? ?? const [])
            .map((e) => '${(e as Map)['station']}역 (${e['reason']})')
            .toList();

  static String _fuelText(Map<String, dynamic> f) =>
      '${f['region']} ${f['label']} ${f['price']}원/L · 연비 ${(f['km_per_l'] as num).toStringAsFixed(1)}km/L';
}
