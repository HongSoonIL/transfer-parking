import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../models.dart';

final _coord = RegExp(r'^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$');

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

  Future<void> _search(String q) async {
    q = q.trim();
    final seq = ++_seq;
    final m = _coord.firstMatch(q);
    if (q.isEmpty || m != null) {
      setState(() {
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
      });
    } on ApiException catch (e) {
      if (seq != _seq || !mounted) return;
      setState(() {
        _items = [];
        _error = e.message;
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
        bottom: _loading
            ? const PreferredSize(preferredSize: Size.fromHeight(2), child: LinearProgressIndicator(minHeight: 2))
            : null,
      ),
      body: ListView(
        children: [
          if (_error != null)
            ListTile(leading: Icon(Icons.error_outline, color: cs.error), title: Text(_error!)),
          if (_notice != null)
            ListTile(
              leading: Icon(Icons.info_outline, color: cs.onSurfaceVariant),
              title: Text(_notice!, style: TextStyle(color: cs.onSurfaceVariant, fontSize: 13)),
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
          if (!_loading && _items.isEmpty && _error == null && _text.text.trim().isNotEmpty)
            const ListTile(title: Text('결과가 없어요')),
        ],
      ),
    );
  }
}
