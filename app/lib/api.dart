import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'config.dart';
import 'models.dart';

class ApiException implements Exception {
  final String message;
  final int? statusCode; // 서버가 답했을 때만
  ApiException(this.message, {this.statusCode});
  @override
  String toString() => message;
}

/// 서버 호출. 처음 보는 경로는 외부 API를 여러 번 불러 수십 초 걸릴 수 있어 타임아웃을 길게 둔다.
class ApiClient {
  final String baseUrl;
  final String appToken;
  final http.Client _http;

  ApiClient(String baseUrl, {http.Client? client, this.appToken = AppConfig.appToken})
      : baseUrl = baseUrl.replaceAll(RegExp(r'/+$'), ''),
        _http = client ?? http.Client();

  Map<String, String> _headers({bool json = false}) => {
        if (json) 'Content-Type': 'application/json',
        if (appToken.isNotEmpty) 'X-App-Token': appToken,
      };

  Future<PlacesResult> places(String q) async {
    final uri = Uri.parse('$baseUrl/places').replace(queryParameters: {'q': q});
    final json = await _send(() => _http.get(uri, headers: _headers()), const Duration(seconds: 15));
    return _read(() => PlacesResult.fromJson(json));
  }

  Future<PlanResult> plan(PlanQuery q) async {
    final json = await _send(
      () => _http.post(Uri.parse('$baseUrl/plans'),
          headers: _headers(json: true), body: jsonEncode(q.toJson())),
      const Duration(seconds: 150),
    );
    return _read(() => PlanResult.fromJson(json));
  }

  /// F8 '자리 없어요': 자리 없던 주차장(확인한 순서대로)을 보내 다음 갈 곳을 받는다. 서버는 대중교통 API를 부르지 않는다.
  Future<ReplanResult> replan(String planId, int rank, List<String> fullLotIds) async {
    final json = await _send(
      () => _http.post(Uri.parse('$baseUrl/plans/${Uri.encodeComponent(planId)}/replan'),
          headers: _headers(json: true),
          body: jsonEncode({'rank': rank, 'full_lot_ids': fullLotIds})),
      const Duration(seconds: 30),
    );
    return _read(() => ReplanResult.fromJson(json));
  }

  Future<Map<String, dynamic>> _send(Future<http.Response> Function() call, Duration timeout) async {
    final http.Response res;
    try {
      res = await call().timeout(timeout);
    } on TimeoutException {
      throw ApiException('서버 응답이 너무 늦어요. 잠시 뒤 다시 시도해 주세요.');
    } catch (_) {
      throw ApiException(AppConfig.canEditServer
          ? '서버에 연결하지 못했어요. 설정에서 서버 주소($baseUrl)를 확인해 주세요.'
          : '서버에 연결하지 못했어요. 인터넷 연결을 확인하고 잠시 뒤 다시 시도해 주세요.');
    }
    final body = utf8.decode(res.bodyBytes, allowMalformed: true);
    if (res.statusCode != 200) {
      throw ApiException(_detail(body) ?? '서버 오류 (${res.statusCode})', statusCode: res.statusCode);
    }
    return _read(() => jsonDecode(body) as Map<String, dynamic>);
  }

  /// 응답을 읽는다. 공용 와이파이 로그인 화면이나 형식이 다른 응답이 와도 빈 화면 대신 안내가 나오게 한다.
  static T _read<T>(T Function() parse) {
    try {
      return parse();
    } catch (_) {
      throw ApiException('서버 응답을 읽지 못했어요. 인터넷 연결을 확인하고 잠시 뒤 다시 시도해 주세요.');
    }
  }

  static String? _detail(String body) {
    try {
      final d = (jsonDecode(body) as Map<String, dynamic>)['detail'];
      if (d is String) return d;
      if (d is List && d.isNotEmpty) {
        // 입력 검사에 걸린 것 (FastAPI 422). 설명이 영어라 그대로 보여주지 않는다
        final loc = (d.first as Map)['loc'] as List? ?? const [];
        return loc.contains('lat') || loc.contains('lng')
            ? '국내에 있는 곳만 찾을 수 있어요. 출발지와 도착지를 다시 골라 주세요.'
            : '입력값을 확인해 주세요.';
      }
    } catch (_) {}
    return null;
  }
}

/// POST /plans 입력 (F1 검색 조건 + F2 차량 설정 + F5 정렬)
class PlanQuery {
  final Place origin;
  final Place dest;
  final DateTime? departAt; // null이면 지금
  final DateTime? returnAt;
  final int? stayMin; // 도착지에서 머무는 시간(분). returnAt과 함께 쓰지 않는다
  final double kmPerL;
  final String fuel;
  final String order; // fast | cheap

  const PlanQuery({
    required this.origin,
    required this.dest,
    required this.kmPerL,
    required this.fuel,
    this.departAt,
    this.returnAt,
    this.stayMin,
    this.order = 'fast',
  });

  PlanQuery withOrder(String o) => PlanQuery(
      origin: origin, dest: dest, departAt: departAt, returnAt: returnAt, stayMin: stayMin,
      kmPerL: kmPerL, fuel: fuel, order: o);

  static String _local(DateTime t) =>
      '${t.year.toString().padLeft(4, '0')}-${_pad(t.month)}-${_pad(t.day)}T${_pad(t.hour)}:${_pad(t.minute)}';
  static String _pad(int v) => v.toString().padLeft(2, '0');

  Map<String, dynamic> toJson() => {
        'origin': origin.toPlanJson(),
        'dest': dest.toPlanJson(),
        if (departAt != null) 'depart_at': _local(departAt!),
        if (returnAt != null) 'return_at': _local(returnAt!),
        if (stayMin != null) 'stay_min': stayMin,
        'km_per_l': kmPerL,
        'fuel': fuel,
        'order': order,
      };
}
