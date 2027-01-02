import 'package:geolocator/geolocator.dart';
import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../format.dart';
import '../models.dart';
import '../settings.dart';
import '../ui/gokkal.dart';
import '../ui/icons.dart';
import '../ui/kit.dart';
import '../ui/theme.dart';
import 'place_search_screen.dart';
import 'results_screen.dart';
import 'settings_screen.dart';

/// F1 경로 검색 입력: 출발지·도착지(장소 검색, 현재 위치), 출발 시각(기본 지금), 귀가 예정 시각 또는 머무는 시간(선택).
class SearchScreen extends StatefulWidget {
  final AppSettings settings;
  final DateTime Function() clock; // 테스트에서 지금 시각을 바꾼다
  const SearchScreen({super.key, required this.settings, this.clock = DateTime.now});

  @override
  State<SearchScreen> createState() => _SearchScreenState();
}

class _SearchScreenState extends State<SearchScreen> {
  Place? _origin;
  Place? _dest;
  DateTime? _departAt; // null = 지금
  DateTime? _returnAt;
  int? _stayMin; // 도착지에서 머무는 시간. _returnAt과 둘 중 하나만 쓴다
  bool _locating = false;

  ApiClient get _api => ApiClient(widget.settings.apiBaseUrl);

  void _toast(String msg) {
    if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
  }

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
      if (mounted) {
        setState(() => _origin = Place(name: '현재 위치', lat: p.latitude, lng: p.longitude, kind: 'current'));
      }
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
    if (picked != null && mounted) setState(() => origin ? _origin = picked : _dest = picked);
  }

  Future<DateTime?> _pickDateTime(DateTime wanted, DateTime first) async {
    final last = first.add(const Duration(days: 30));
    // 전에 고른 시각이 그사이 고를 수 있는 범위를 벗어났으면(날이 바뀜, 출발을 앞당김) 달력이 열리지 않는다
    final initial = wanted.isBefore(first) || wanted.isAfter(last) ? first : wanted;
    final date = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: DateTime(first.year, first.month, first.day),
      lastDate: last,
    );
    if (date == null || !mounted) return null;
    final time = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(initial));
    if (time == null) return null;
    return DateTime(date.year, date.month, date.day, time.hour, time.minute);
  }

  Future<void> _pickDepart() async {
    final now = widget.clock();
    final t = await _pickDateTime(_departAt ?? now.add(const Duration(minutes: 30)), now);
    if (t == null || !mounted) return;
    setState(() => _departAt = t.isAfter(now.add(const Duration(minutes: 5))) ? t : null);
    if (t.isBefore(now.subtract(const Duration(minutes: 5)))) _toast('이미 지난 시각이라 지금 출발로 찾을게요.');
  }

  Future<void> _pickReturn() async {
    final base = _departAt ?? widget.clock();
    final suggestion = _returnAt ?? DateTime(base.year, base.month, base.day, 18);
    final t = await _pickDateTime(suggestion.isAfter(base) ? suggestion : base.add(const Duration(hours: 8)), base);
    if (t == null || !mounted) return;
    if (!t.isAfter(base)) {
      _toast('귀가 예정 시각은 출발 시각보다 뒤여야 해요.');
      return;
    }
    setState(() {
      _returnAt = t;
      _stayMin = null;
    });
  }

  Future<void> _pickStay() async {
    final v = await showModalBottomSheet<int>(
      context: context,
      isScrollControlled: true,
      builder: (_) => StaySheet(initial: _stayMin ?? 180),
    );
    if (v == null || !mounted) return;
    setState(() {
      _stayMin = v;
      _returnAt = null;
    });
  }

  void _swap() => setState(() {
        final o = _origin;
        _origin = _dest;
        _dest = o;
      });

  Future<void> _openSettings() async {
    await Navigator.of(context).push(MaterialPageRoute(builder: (_) => SettingsScreen(settings: widget.settings)));
    if (mounted) setState(() {});
  }

  void _search() {
    final from = _origin, to = _dest;
    if (from == null || to == null) return;
    if ((from.lat - to.lat).abs() < 0.0005 && (from.lng - to.lng).abs() < 0.0005) {
      _toast('출발지와 도착지가 같아요. 한 곳을 바꿔 주세요.'); // 50m 안쪽이면 같은 곳으로 본다
      return;
    }
    final s = widget.settings;
    final now = widget.clock();
    if (_departAt != null && _departAt!.isBefore(now.subtract(const Duration(minutes: 10)))) {
      _toast('출발 시각이 이미 지났어요. 다시 골라 주세요.'); // 10분까지는 서버도 받는다
      return;
    }
    if (_returnAt != null && !_returnAt!.isAfter(_departAt ?? now)) {
      _toast(_departAt == null ? '귀가 예정 시각이 이미 지났어요. 다시 골라 주세요.' : '귀가 예정 시각이 출발 시각보다 빨라요. 다시 골라 주세요.');
      return;
    }
    final q = PlanQuery(
      origin: from, dest: to, departAt: _departAt, returnAt: _returnAt, stayMin: _stayMin,
      kmPerL: s.kmPerL, fuel: s.fuel);
    Navigator.of(context).push(MaterialPageRoute(builder: (_) => ResultsScreen(settings: s, query: q)));
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.settings;
    final now = widget.clock();
    return Scaffold(
      body: SafeArea(
        bottom: false,
        child: ListView(
          padding: const EdgeInsets.only(bottom: 32),
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 4, 8, 0),
              child: Row(children: [
                const Gokkal(size: 30),
                const SizedBox(width: 5),
                Expanded(child: Text('대고타', style: jua(19))),
                IconButton(
                  tooltip: '설정',
                  onPressed: _openSettings,
                  icon: const Ico(AppIcon.settings, size: 24, color: AppColors.ink),
                ),
              ]),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 6, 14, 0),
              child: Row(crossAxisAlignment: CrossAxisAlignment.end, children: [
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      Text(greeting(now),
                          style: const TextStyle(fontSize: 13.5, fontWeight: FontWeight.w600, color: AppColors.brand)),
                      const SizedBox(height: 4),
                      Semantics(header: true, child: Text(keepAll('오늘은 어디까지\n가세요?'), style: jua(31, height: 1.2))),
                    ]),
                  ),
                ),
                const Gokkal(mood: GokkalMood.wave, size: 104),
              ]),
            ),
            AppCard(
              margin: const EdgeInsets.fromLTRB(16, 10, 16, 0),
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 4),
              child: Column(children: [
                _PlaceRow(
                  label: '출발지',
                  hint: '어디서 출발하세요?',
                  place: _origin,
                  lead: const _Disc(color: AppColors.mint, child: _Dot()),
                  onTap: () => _pickPlace(true),
                  action: IconButton(
                    tooltip: '현재 위치 사용',
                    onPressed: _locating ? null : _useCurrentLocation,
                    icon: _locating
                        ? const SizedBox(width: 20, height: 20, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Ico(AppIcon.locate, size: 22, color: AppColors.brand),
                  ),
                ),
                const DashedDivider(),
                _PlaceRow(
                  label: '도착지',
                  hint: '어디로 가세요?',
                  place: _dest,
                  lead: const _Disc(color: AppColors.coneSoft, child: Ico(AppIcon.pin, size: 20, color: AppColors.coneDeep)),
                  onTap: () => _pickPlace(false),
                  action: IconButton(
                    tooltip: '출발지와 바꾸기',
                    onPressed: _swap,
                    icon: const Ico(AppIcon.swap, size: 22, color: AppColors.sub),
                  ),
                ),
              ]),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 10, 16, 0),
              child: IntrinsicHeight(
                child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  Expanded(
                    child: _TimeChip(
                      icon: AppIcon.clock,
                      label: '출발',
                      value: _departAt == null ? '지금 출발' : relativeDateTime(_departAt!, now),
                      onTap: _pickDepart,
                      onClear: _departAt == null ? null : () => setState(() => _departAt = null),
                      clearTooltip: '지금 출발로',
                    ),
                  ),
                  const SizedBox(width: 8),
                  Expanded(
                    child: _TimeChip(
                      icon: AppIcon.home,
                      label: '귀가 예정 (선택)',
                      value: _returnAt == null ? '정하지 않음' : relativeDateTime(_returnAt!, now),
                      muted: _returnAt == null,
                      onTap: _pickReturn,
                      onClear: _returnAt == null ? null : () => setState(() => _returnAt = null),
                      clearTooltip: '귀가 예정 지우기',
                    ),
                  ),
                ]),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
              child: _TimeChip(
                icon: AppIcon.pin,
                label: '도착지에서 머무는 시간 (선택)',
                value: _stayMin == null ? '정하지 않음' : duration(_stayMin!),
                muted: _stayMin == null,
                onTap: _pickStay,
                onClear: _stayMin == null ? null : () => setState(() => _stayMin = null),
                clearTooltip: '머무는 시간 지우기',
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 6, 16, 0),
              child: InkWell(
                onTap: _openSettings,
                borderRadius: BorderRadius.circular(14),
                child: Padding(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 8),
                  child: Row(children: [
                    const Ico(AppIcon.car, size: 17, color: AppColors.sub),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text('${fuelLabels[s.fuel]} · 연비 ${s.kmPerL.toStringAsFixed(1)}km/L',
                          style: const TextStyle(fontSize: 13.5, color: AppColors.sub, fontFeatures: tabular)),
                    ),
                    const Ico(AppIcon.chevronRight, size: 17, color: AppColors.faint, semanticLabel: '차량 정보 바꾸기'),
                  ]),
                ),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 0),
              child: PrimaryButton(
                label: '환승 경로 찾기',
                icon: AppIcon.search,
                onPressed: _origin != null && _dest != null ? _search : null,
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 22, 16, 0),
              child: GokkalTalk(
                gokkal: const Gokkal(mood: GokkalMood.happy, size: 46),
                bubble: Bubble(
                  color: AppColors.tip,
                  child: Text.rich(
                    TextSpan(children: [
                      TextSpan(text: keepAll('머무는 시간이나 귀가 예정 시각을 넣으면 대중교통 왕복 시간까지 더해 주차비를 계산해요. 비워 두면 ')),
                      TextSpan(text: keepAll('1일 요금'), style: const TextStyle(fontWeight: FontWeight.w700)),
                      TextSpan(text: keepAll('(없으면 9시간)으로 계산해요.')),
                    ]),
                    style: const TextStyle(fontSize: 13.5, height: 1.42),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _Disc extends StatelessWidget {
  final Color color;
  final Widget child;
  const _Disc({required this.color, required this.child});

  @override
  Widget build(BuildContext context) => Container(
        width: 38,
        height: 38,
        alignment: Alignment.center,
        decoration: BoxDecoration(color: color, shape: BoxShape.circle),
        child: child,
      );
}

class _Dot extends StatelessWidget {
  const _Dot();

  @override
  Widget build(BuildContext context) => Container(
      width: 14, height: 14, decoration: const BoxDecoration(color: AppColors.brand, shape: BoxShape.circle));
}

/// 출발지·도착지 한 줄 (누르면 장소 검색)
class _PlaceRow extends StatelessWidget {
  final String label;
  final String hint;
  final Place? place;
  final Widget lead;
  final VoidCallback onTap;
  final Widget action;
  const _PlaceRow({
    required this.label,
    required this.hint,
    required this.place,
    required this.lead,
    required this.onTap,
    required this.action,
  });

  @override
  Widget build(BuildContext context) {
    final p = place;
    return Row(children: [
      Expanded(
        child: Semantics(
          button: true,
          label: '$label ${p?.name ?? '고르기'}',
          excludeSemantics: true,
          child: InkWell(
            onTap: onTap,
            borderRadius: BorderRadius.circular(16),
            child: Container(
              constraints: const BoxConstraints(minHeight: 66), // 글자를 크게 쓰면 줄도 함께 높아진다
              padding: const EdgeInsets.symmetric(vertical: 4),
              child: Row(children: [
                lead,
                const SizedBox(width: 12),
                Expanded(
                  child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(label, style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.faint)),
                    Text(
                      p?.name ?? hint,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 17,
                        fontWeight: p == null ? FontWeight.w500 : FontWeight.w700,
                        color: p == null ? AppColors.faint : AppColors.ink,
                      ),
                    ),
                    if (p != null && p.address.isNotEmpty)
                      Text(p.address,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(fontSize: 11.5, color: AppColors.sub)),
                  ]),
                ),
              ]),
            ),
          ),
        ),
      ),
      action,
    ]);
  }
}

/// 머무는 시간 고르기: 자주 쓰는 시간을 누르거나 30분씩 조절한다. 고른 분을 돌려준다.
class StaySheet extends StatefulWidget {
  final int initial;
  const StaySheet({super.key, required this.initial});

  static const minMin = 30;
  static const maxMin = 24 * 60;
  static const presets = [60, 120, 180, 240, 360, 480, 540, 720];

  @override
  State<StaySheet> createState() => _StaySheetState();
}

class _StaySheetState extends State<StaySheet> {
  late int _min = widget.initial;

  void _set(int v) => setState(() => _min = v.clamp(StaySheet.minMin, StaySheet.maxMin));

  @override
  Widget build(BuildContext context) => SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.fromLTRB(20, 20, 20, 16),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text('도착지에서 얼마나 머무세요?', style: jua(20)),
            const SizedBox(height: 6),
            Text(keepAll('주차 시간은 여기에 대중교통 왕복 시간을 더해 계산해요.'),
                style: const TextStyle(fontSize: 13.5, color: AppColors.sub, height: 1.4)),
            const SizedBox(height: 14),
            Row(children: [
              IconButton.outlined(
                tooltip: '30분 줄이기',
                onPressed: _min > StaySheet.minMin ? () => _set(_min - 30) : null,
                icon: const Text('−', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
              ),
              Expanded(
                child: Text(duration(_min),
                    key: const Key('stay-value'), textAlign: TextAlign.center, style: jua(26)),
              ),
              IconButton.outlined(
                tooltip: '30분 늘리기',
                onPressed: _min < StaySheet.maxMin ? () => _set(_min + 30) : null,
                icon: const Text('+', style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
              ),
            ]),
            const SizedBox(height: 12),
            Wrap(spacing: 8, runSpacing: 4, alignment: WrapAlignment.center, children: [
              for (final m in StaySheet.presets)
                ChoiceChip(label: Text(duration(m)), selected: _min == m, onSelected: (_) => _set(m)),
            ]),
            const SizedBox(height: 14),
            PrimaryButton(label: '이 시간으로 계산', icon: AppIcon.check, onPressed: () => Navigator.of(context).pop(_min)),
          ]),
        ),
      );
}

/// 출발·귀가 시각, 머무는 시간 칩
class _TimeChip extends StatelessWidget {
  final AppIcon icon;
  final String label;
  final String value;
  final bool muted;
  final VoidCallback onTap;
  final VoidCallback? onClear;
  final String clearTooltip;
  const _TimeChip({
    required this.icon,
    required this.label,
    required this.value,
    required this.onTap,
    required this.clearTooltip,
    this.muted = false,
    this.onClear,
  });

  @override
  Widget build(BuildContext context) => Material(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Padding(
            padding: EdgeInsets.fromLTRB(13, 11, onClear == null ? 13 : 2, 11),
            child: Row(children: [
              Ico(icon, size: 19, color: AppColors.ink),
              const SizedBox(width: 8),
              Expanded(
                child: Semantics(
                  button: true,
                  label: '$label $value',
                  excludeSemantics: true,
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: AppColors.faint)),
                    // 며칠 뒤('1월 14일(목) 08:00')면 반쪽 칸에 한 줄로 들어가지 않는다. 시각이 잘리지 않게 줄을 바꾼다
                    Text(value,
                        style: TextStyle(
                          fontSize: 14.5,
                          fontWeight: muted ? FontWeight.w500 : FontWeight.w700,
                          color: muted ? AppColors.sub : AppColors.ink,
                          fontFeatures: tabular,
                        )),
                  ]),
                ),
              ),
              if (onClear != null)
                IconButton(
                  tooltip: clearTooltip,
                  visualDensity: VisualDensity.compact,
                  onPressed: onClear,
                  icon: const Ico(AppIcon.close, size: 16, color: AppColors.faint),
                ),
            ]),
          ),
        ),
      );
}
