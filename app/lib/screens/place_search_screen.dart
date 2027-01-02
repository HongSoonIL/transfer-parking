import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../format.dart';
import '../models.dart';

final _coord = RegExp(r'^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$');
final _partialJamo = RegExp(r'[ㄱ-ㅎㅏ-ㅣ]+$');

/// 아직 다 치지 않은 끝 글자(자음·모음만 있는 것)는 빼고 찾는다: '중앙ㄷ' → '중앙'
String searchText(String typed) => typed.trim().replaceFirst(_partialJamo, '').trim();

/// F1 장소 검색: 서버 /places (역 이름 + 카카오 로컬). '위도,경도'도 바로 받는다.
class PlaceSearchScreen extends StatefulWidget {
  final ApiClient api;
  final String title;
  const PlaceSearchScreen({super.key, required this.api, required this.title});

  @override
  State<PlaceSearchScreen> createState() => _PlaceSearchScreenState();
}

class _PlaceSearchScreenState extends State<PlaceSearchScreen> {
  final _text = TextEditingController();
  Timer? _debounce;
  List<Place> _items = [];
  String? _notice;
  String? _error;
  String _asked = ''; // 마지막으로 물어본 검색어 (답을 기다리는 중이거나 받았다). 같은 말을 두 번 묻지 않는다
  String _answered = ''; // 결과를 받은 마지막 검색어
  bool _loading = false;
  int _seq = 0;

  @override
  void dispose() {
    _debounce?.cancel();
    _text.dispose();
    super.dispose();
  }

  void _onChanged(String q) {
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 400), () => _search(q));
  }

  Future<void> _search(String typed) async {
    _debounce?.cancel(); // 키보드의 검색 버튼을 누르면 기다리던 검색을 또 하지 않는다
    final q = searchText(typed);
    if (q.isNotEmpty && q == _asked) return;
    _asked = q;
    final seq = ++_seq;
    final m = _coord.firstMatch(q);
    if (q.isEmpty || m != null) {
      setState(() {
        _answered = '';
        _items = m == null
            ? []
            : [Place(name: q, lat: double.parse(m.group(1)!), lng: double.parse(m.group(2)!), kind: 'coord')];
        _notice = _error = null;
        _loading = false;
      });
      return;
    }
    setState(() => _loading = true);
    try {
      final r = await widget.api.places(q);
      if (seq != _seq || !mounted) return;
      setState(() {
        _items = r.items;
        _notice = r.notice;
        _error = null;
        _answered = q;
      });
    } on ApiException catch (e) {
      if (seq != _seq || !mounted) return;
      setState(() {
        _items = [];
        _notice = null;
        _error = e.message;
        _asked = _answered = ''; // 같은 말로 다시 찾을 수 있게
      });
    } finally {
      if (seq == _seq && mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        title: TextField(
          controller: _text,
          autofocus: true,
          textInputAction: TextInputAction.search,
          decoration: InputDecoration(hintText: '${widget.title} 검색 (역 이름, 장소, 위도,경도)', border: InputBorder.none),
          onChanged: _onChanged,
          onSubmitted: _search,
        ),
        // 높이를 늘 2로 둔다. bottom을 넣었다 뺐다 하면 AppBar 안쪽 구조가 바뀌어 입력창이 새로 만들어지고,
        // 한글을 조합하던 키보드가 앞 글자를 다음 글자로 덮어써 치던 글자가 사라진다.
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(2),
          child: SizedBox(height: 2, child: _loading ? const LinearProgressIndicator(minHeight: 2) : null),
        ),
      ),
      body: ListView(
        children: [
          if (_error != null)
            ListTile(leading: Icon(Icons.error_outline, color: cs.error), title: Text(keepAll(_error!))),
          if (_notice != null)
            ListTile(
              leading: Icon(Icons.info_outline, color: cs.onSurfaceVariant),
              title: Text(keepAll(_notice!), style: TextStyle(color: cs.onSurfaceVariant, fontSize: 13)),
            ),
          for (final p in _items)
            ListTile(
              leading: Icon(switch (p.kind) {
                'station' => Icons.train_outlined,
                'coord' => Icons.pin_drop_outlined,
                _ => Icons.place_outlined,
              }),
              title: Text(p.name),
              subtitle: p.address.isEmpty ? null : Text(p.address),
              onTap: () => Navigator.of(context).pop(p),
            ),
          if (!_loading && _items.isEmpty && _error == null && _answered.isNotEmpty)
            ListTile(title: Text("'$_answered' 검색 결과가 없어요")),
        ],
      ),
    );
  }
}
