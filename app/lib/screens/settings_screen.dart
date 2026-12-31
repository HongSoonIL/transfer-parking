import 'package:material_ui/material_ui.dart';

import '../alarm.dart';
import '../config.dart';
import '../settings.dart';
import 'search_screen.dart';

/// F2 차량 설정 (연비·유종, 기기에 저장) + 자주 쓰는 내비 + F9 귀가 알림 시간 + 서버 주소(개발용 빌드만).
class SettingsScreen extends StatefulWidget {
  final AppSettings settings;
  final bool firstRun;
  const SettingsScreen({super.key, required this.settings, this.firstRun = false});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _form = GlobalKey<FormState>();
  late final _kmpl = TextEditingController(text: widget.settings.kmPerL.toStringAsFixed(1));
  late final _server = TextEditingController(text: widget.settings.apiBaseUrl);
  late String _fuel = widget.settings.fuel;
  late String? _nav = widget.settings.navApp;
  late int _lead = widget.settings.alarmLeadMin;
  late bool _auto = widget.settings.alarmAuto;

  @override
  void dispose() {
    _kmpl.dispose();
    _server.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    if (!_form.currentState!.validate()) return;
    final s = widget.settings;
    await s.saveVehicle(kmPerL: double.parse(_kmpl.text.trim()), fuel: _fuel);
    if (s.canEditServer) await s.saveApiBaseUrl(_server.text);
    await s.saveNavApp(_nav);
    await s.saveAlarm(leadMin: _lead, auto: _auto);
    if (!mounted) return;
    if (widget.firstRun) {
      Navigator.of(context).pushReplacement(MaterialPageRoute(builder: (_) => SearchScreen(settings: s)));
    } else {
      Navigator.of(context).pop();
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return Scaffold(
      // 첫 실행 화면에는 뒤로 가기 버튼이 없어서 제목을 본문 여백에 맞춘다
      appBar: AppBar(titleSpacing: widget.firstRun ? 20 : null, title: Text(widget.firstRun ? '차량 정보' : '설정')),
      body: Form(
        key: _form,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            if (widget.firstRun) ...[
              Text('왕복 유류비를 계산하려고 한 번만 물어볼게요.', style: t.bodyLarge),
              const SizedBox(height: 20),
            ],
            Text('유종', style: t.titleSmall),
            const SizedBox(height: 8),
            SegmentedButton<String>(
              segments: [for (final e in fuelLabels.entries) ButtonSegment(value: e.key, label: Text(e.value))],
              selected: {_fuel},
              onSelectionChanged: (v) => setState(() => _fuel = v.first),
            ),
            const SizedBox(height: 20),
            TextFormField(
              controller: _kmpl,
              keyboardType: const TextInputType.numberWithOptions(decimal: true),
              decoration: const InputDecoration(labelText: '연비', suffixText: 'km/L', border: OutlineInputBorder()),
              validator: (v) {
                final n = double.tryParse((v ?? '').trim());
                if (n == null || n <= 0 || n > 60) return '1~60 사이 숫자로 입력해 주세요';
                return null;
              },
            ),
            if (!widget.firstRun) ...[
              const SizedBox(height: 28),
              Text('운전 안내 앱', style: t.titleSmall),
              const SizedBox(height: 8),
              SegmentedButton<String>(
                segments: [
                  const ButtonSegment(value: '', label: Text('매번 묻기')),
                  for (final e in availableNavLabels().entries) ButtonSegment(value: e.key, label: Text(e.value)),
                ],
                selected: {_nav ?? ''},
                onSelectionChanged: (v) => setState(() => _nav = v.first.isEmpty ? null : v.first),
              ),
              const SizedBox(height: 28),
              Text('귀가 마감 알림', style: t.titleSmall),
              const SizedBox(height: 8),
              SegmentedButton<int>(
                segments: [for (final m in alarmLeadChoices) ButtonSegment(value: m, label: Text('$m분 전'))],
                selected: {_lead},
                showSelectedIcon: false,
                onSelectionChanged: (v) => setState(() => _lead = v.first),
              ),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                value: _auto,
                onChanged: (v) => setState(() => _auto = v),
                title: const Text('운전 안내를 시작하면 알림 맞추기'),
              ),
              if (widget.settings.canEditServer) ...[
                const SizedBox(height: 20),
                TextFormField(
                  controller: _server,
                  keyboardType: TextInputType.url,
                  decoration: InputDecoration(
                    labelText: '서버 주소 (개발용)',
                    helperText: '비우면 기본값 ${AppConfig.defaultApiBaseUrl}',
                    border: const OutlineInputBorder(),
                  ),
                  validator: (v) {
                    final s = (v ?? '').trim();
                    if (s.isEmpty) return null;
                    final u = Uri.tryParse(s);
                    return (u == null || !u.hasScheme || u.host.isEmpty) ? 'http://IP:8000 형식으로 입력해 주세요' : null;
                  },
                ),
              ],
            ],
            const SizedBox(height: 28),
            FilledButton(onPressed: _save, child: Text(widget.firstRun ? '시작하기' : '저장')),
          ],
        ),
      ),
    );
  }
}
