import 'package:material_ui/material_ui.dart';

import '../models.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';

/// "Why did you not place it?" The bot leaves the share out of its books, so its results stay true.
class SkipScreen extends StatefulWidget {
  const SkipScreen({super.key, required this.order, required this.paper});

  final Order order;
  final bool paper;

  @override
  State<SkipScreen> createState() => _SkipScreenState();
}

class _SkipScreenState extends State<SkipScreen> {
  int _picked = 0;
  bool _busy = false;
  String? _error;

  List<String> get _reasons => widget.order.isBuy ? Words.skipReasons : Words.sellSkipReasons;

  Future<void> _save() async {
    if (_busy) return; // a double tap sends one request
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = SessionScope.of(context).api;
    final saved = await guard(context, () => api.skip(widget.order.id, _reasons[_picked]), (problem) {
      if (mounted) setState(() => _error = ProblemBox.text(problem));
    });
    if (!mounted) return;
    if (saved == null) {
      setState(() => _busy = false);
      return;
    }
    Navigator.of(context).popUntil((r) => r.isFirst); // Main asks the server again
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: SingleChildScrollView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            BackLabel(widget.order.symbol),
            const Padding(padding: EdgeInsets.fromLTRB(4, 4, 4, 0), child: Text(Words.skipTitle, style: TextStyle(fontSize: 32, fontWeight: FontWeight.w700, height: 1.2))),
            const Padding(padding: EdgeInsets.fromLTRB(4, 6, 4, 18), child: Text(Words.skipHelp, style: TextStyle(fontSize: 17, color: Palette.muted))),
            if (widget.paper) const PaperBanner(),
            Material(
              color: Palette.white,
              borderRadius: BorderRadius.circular(20),
              clipBehavior: Clip.antiAlias,
              child: RadioGroup<int>(
                key: const Key('reasons'),
                groupValue: _picked,
                onChanged: (v) => setState(() => _picked = v ?? _picked),
                child: Column(children: [
                  for (var i = 0; i < _reasons.length; i++)
                    RadioListTile<int>(key: Key('reason-$i'), value: i, title: Text(_reasons[i], style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w500))),
                ]),
              ),
            ),
            if (_error != null) Padding(padding: const EdgeInsets.only(top: 14), child: Text(_error!, key: const Key('skip-error'), style: const TextStyle(fontSize: 17, color: Palette.danger))),
            const SizedBox(height: 20),
            FilledButton(key: const Key('skip-save'), onPressed: _busy ? null : _save, child: Text(_busy ? '…' : Words.save)),
          ])),
        ),
      );
}
