import 'package:geolocator/geolocator.dart';
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../format.dart';
import '../models.dart';
import '../settings.dart';
import 'place_search_screen.dart';
import 'results_screen.dart';
import 'settings_screen.dart';

/// F1 경로 검색 입력: 출발지·도착지(장소 검색, 현재 위치), 출발 시각(기본 지금), 귀가 예정 시각(선택).
class SearchScreen extends StatefulWidget {
  final AppSettings settings;
  const SearchScreen({super.key, required this.settings});

  @override
  State<SearchScreen> createState() => _SearchScreenState();
}

class _SearchScreenState extends State<SearchScreen> {
  Place? _origin;
  Place? _dest;
  DateTime? _departAt; // null = 지금
  DateTime? _returnAt;
  bool _locating = false;

  ApiClient get _api => ApiClient(widget.settings.apiBaseUrl);

  void _toast(String msg) => ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));

  Future<void> _useCurrentLocation() async {
    setState(() => _locating = true);
    try {
      if (!await Geolocator.isLocationServiceEnabled()) {
        _toast('위치 서비스가 꺼져 있어요.');
        return;
      }
      var perm = await Geolocator.checkPermission();
      if (perm == LocationPermission.denied) perm = await Geolocator.requestPermission();
      if (perm == LocationPermission.denied || perm == LocationPermission.deniedForever) {
        _toast('위치 권한이 없어 현재 위치를 쓸 수 없어요.');
        return;
      }
      final p = await Geolocator.getCurrentPosition(
        locationSettings: const LocationSettings(accuracy: LocationAccuracy.high, timeLimit: Duration(seconds: 20)),
      );
      setState(() => _origin = Place(name: '현재 위치', lat: p.latitude, lng: p.longitude, kind: 'current'));
    } catch (e) {
      _toast('현재 위치를 가져오지 못했어요.');
    } finally {
      if (mounted) setState(() => _locating = false);
    }
  }

  Future<void> _pickPlace(bool origin) async {
    final picked = await Navigator.of(context).push<Place>(MaterialPageRoute(
      builder: (_) => PlaceSearchScreen(api: _api, title: origin ? '출발지' : '도착지'),
    ));
    if (picked != null) setState(() => origin ? _origin = picked : _dest = picked);
  }

  Future<DateTime?> _pickDateTime(DateTime initial, DateTime first) async {
    final date = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(first.year, first.month, first.day),
      lastDate: first.add(const Duration(days: 30)),
    );
    if (date == null || !mounted) return null;
    final time = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(initial));
    if (time == null) return null;
    return DateTime(date.year, date.month, date.day, time.hour, time.minute);
  }

  Future<void> _pickDepart() async {
    final now = DateTime.now();
    final t = await _pickDateTime(_departAt ?? now.add(const Duration(minutes: 30)), now);
    if (t == null) return;
    setState(() => _departAt = t.isAfter(now.add(const Duration(minutes: 5))) ? t : null);
  }

  Future<void> _pickReturn() async {
    final base = _departAt ?? DateTime.now();
    final suggestion = _returnAt ?? DateTime(base.year, base.month, base.day, 18);
    final t = await _pickDateTime(suggestion.isAfter(base) ? suggestion : base.add(const Duration(hours: 8)), base);
    if (t == null) return;
    if (!t.isAfter(base)) {
      _toast('귀가 예정 시각은 출발 시각보다 뒤여야 해요.');
      return;
    }
    setState(() => _returnAt = t);
  }

  void _swap() => setState(() {
        final o = _origin;
        _origin = _dest;
        _dest = o;
      });

  void _search() {
    if (_origin == null || _dest == null) return;
    final s = widget.settings;
    if (_returnAt != null && !_returnAt!.isAfter(_departAt ?? DateTime.now())) {
      _toast('귀가 예정 시각이 이미 지났어요. 다시 골라 주세요.');
      return;
    }
    final q = PlanQuery(
      origin: _origin!, dest: _dest!, departAt: _departAt, returnAt: _returnAt, kmPerL: s.kmPerL, fuel: s.fuel);
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => ResultsScreen(settings: s, query: q)));
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.settings;
    final now = DateTime.now();
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        title: const Text('환승주차 길찾기'),
        actions: [
          IconButton(
            tooltip: '설정',
            icon: const Icon(Icons.settings_outlined),
            onPressed: () async {
              await Navigator.of(context)
                  .push(MaterialPageRoute(builder: (_) => SettingsScreen(settings: widget.settings)));
              setState(() {});
            },
          ),
        ],
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Card(
            child: Column(children: [
              _PlaceTile(
                icon: Icons.trip_origin,
                hint: '출발지',
                place: _origin,
                onTap: () => _pickPlace(true),
                trailing: IconButton(
                  tooltip: '현재 위치 사용',
                  onPressed: _locating ? null : _useCurrentLocation,
                  icon: _locating
                      ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.my_location),
                ),
              ),
              const Divider(height: 1),
              _PlaceTile(
                icon: Icons.place,
                hint: '도착지',
                place: _dest,
                onTap: () => _pickPlace(false),
                trailing: IconButton(tooltip: '출발지와 바꾸기', onPressed: _swap, icon: const Icon(Icons.swap_vert)),
              ),
            ]),
          ),
          const SizedBox(height: 12),
          Card(
            child: Column(children: [
              ListTile(
                leading: const Icon(Icons.schedule),
                title: const Text('출발'),
                subtitle: Text(_departAt == null ? '지금 출발' : relativeDateTime(_departAt!, now)),
                trailing: _departAt == null
                    ? null
                    : IconButton(
                        tooltip: '지금 출발로',
                        icon: const Icon(Icons.close),
                        onPressed: () => setState(() => _departAt = null)),
                onTap: _pickDepart,
              ),
              const Divider(height: 1),
              ListTile(
                leading: const Icon(Icons.home_outlined),
                title: const Text('귀가 예정 (선택)'),
                subtitle: Text(_returnAt == null
                    ? '정하지 않음 · 주차비는 1일 요금으로 계산'
                    : '${relativeDateTime(_returnAt!, now)} 도착지에서 출발'),
                trailing: _returnAt == null
                    ? null
                    : IconButton(
                        tooltip: '귀가 예정 지우기',
                        icon: const Icon(Icons.close),
                        onPressed: () => setState(() => _returnAt = null)),
                onTap: _pickReturn,
              ),
            ]),
          ),
          const SizedBox(height: 8),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 8),
            child: Text('${fuelLabels[s.fuel]} · 연비 ${s.kmPerL.toStringAsFixed(1)}km/L',
                style: TextStyle(color: cs.onSurfaceVariant)),
          ),
          const SizedBox(height: 20),
          FilledButton.icon(
            onPressed: _origin != null && _dest != null ? _search : null,
            icon: const Icon(Icons.search),
            label: const Padding(padding: EdgeInsets.symmetric(vertical: 12), child: Text('환승 경로 찾기')),
          ),
        ],
      ),
    );
  }
}

class _PlaceTile extends StatelessWidget {
  final IconData icon;
  final String hint;
  final Place? place;
  final VoidCallback onTap;
  final Widget? trailing;

  const _PlaceTile({required this.icon, required this.hint, required this.place, required this.onTap, this.trailing});

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return ListTile(
      leading: Icon(icon, color: cs.primary),
      title: Text(place?.name ?? hint, style: place == null ? TextStyle(color: cs.onSurfaceVariant) : null),
      subtitle: place == null || place!.address.isEmpty ? null : Text(place!.address, maxLines: 1),
      trailing: trailing,
      onTap: onTap,
    );
  }
}
