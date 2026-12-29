import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';

final _amount = RegExp(r'^\d{1,12}(\.\d{1,2})?$');

/// Change the most money the bot may use in one market. Two steps: type it with the password, then read old and
/// new and say yes once more. The password is kept only in this screen, and only until the call is done.
class CapitalLimitScreen extends StatefulWidget {
  const CapitalLimitScreen({super.key, required this.safety, required this.paper});

  final Safety safety;
  final bool paper;

  @override
  State<CapitalLimitScreen> createState() => _CapitalLimitScreenState();
}

class _CapitalLimitScreenState extends State<CapitalLimitScreen> {
  final _amountField = TextEditingController();
  final _password = TextEditingController();
  num? _newAmount;
  bool _review = false;
  bool _busy = false;
  bool _done = false;
  String? _error;

  Safety get s => widget.safety;

  @override
  void dispose() {
    _amountField.dispose();
    _password.dispose();
    super.dispose();
  }

  void _toReview() {
    final text = latinDigits(_amountField.text.trim());
    final value = _amount.hasMatch(text) ? num.parse(text) : null;
    if (value == null || value <= 0) {
      setState(() => _error = Words.badAmount);
      return;
    }
    if (_password.text.isEmpty) {
      setState(() => _error = Words.enterPassword);
      return;
    }
    setState(() {
      _newAmount = value;
      _review = true;
      _error = null;
    });
  }

  Future<void> _save() async {
    if (_busy) return; // a double tap sends one request
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = SessionScope.of(context).api;
    final password = _password.text;
    final result = await guard(context, () => api.setCapitalLimit(s.market, _newAmount!, password), (problem) {
      if (!mounted) return;
      setState(() => _error = ProblemBox.text(problem));
    });
    if (!mounted) return;
    if (result == null) {
      // Wrong password or no connection: back to the first step, the password is cleared.
      setState(() {
        _busy = false;
        _review = false;
        _password.clear();
      });
      return;
    }
    _password.clear();
    setState(() {
      _busy = false;
      _done = true;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: SingleChildScrollView(
            padding: const EdgeInsets.fromLTRB(16, 8, 16, 24),
            child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              BackLabel(Words.safetyTitle),
              const Padding(padding: EdgeInsets.fromLTRB(4, 4, 4, 12), child: Text(Words.capitalTitle, style: TextStyle(fontSize: 32, fontWeight: FontWeight.w800))),
              if (widget.paper) const PaperBanner(),
              if (_done) ..._doneView() else if (_review) ..._reviewView() else ..._inputView(),
            ]),
          ),
        ),
      );

  List<Widget> _inputView() => [
        Text('${Words.newLimit} (${s.currency})', style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        TextField(
          key: const Key('capital-field'),
          controller: _amountField,
          keyboardType: const TextInputType.numberWithOptions(decimal: true),
          autocorrect: false,
          enableSuggestions: false,
          style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w700),
          decoration: InputDecoration(filled: true, fillColor: Palette.white, border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none)),
        ),
        const SizedBox(height: 14),
        const Text(Words.password, style: TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        TextField(
          key: const Key('capital-password'),
          controller: _password,
          obscureText: true,
          autocorrect: false,
          enableSuggestions: false,
          style: const TextStyle(fontSize: 22),
          decoration: InputDecoration(filled: true, fillColor: Palette.white, border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none)),
        ),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, key: const Key('capital-error'), style: const TextStyle(fontSize: 17, color: Palette.danger))),
        const SizedBox(height: 20),
        FilledButton(key: const Key('capital-review'), onPressed: _toReview, child: const Text(Words.showReview)),
      ];

  List<Widget> _reviewView() => [
        const Text(Words.reviewTitle, style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700)),
        const SizedBox(height: 12),
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(Words.oldLimit, style: const TextStyle(fontSize: 15, color: Palette.muted)),
            Text(s.maxCapital == null ? Words.capitalNotSet : moneyExact(s.currency, s.maxCapital!), key: const Key('review-old'), style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w700)),
            const SizedBox(height: 10),
            const Text(Words.newLimit, style: TextStyle(fontSize: 15, color: Palette.muted)),
            Text(moneyExact(s.currency, _newAmount!), key: const Key('review-new'), style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800)),
          ]),
        ),
        const SizedBox(height: 12),
        const Text(Words.nextRunNote, style: TextStyle(fontSize: 16)),
        const Text(Words.lowerSellsNothing, style: TextStyle(fontSize: 16)),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, key: const Key('capital-error'), style: const TextStyle(fontSize: 17, color: Palette.danger))),
        const SizedBox(height: 20),
        FilledButton(key: const Key('capital-save'), onPressed: _busy ? null : _save, child: Text(_busy ? '…' : Words.yesChange)),
        const SizedBox(height: 10),
        OutlinedButton(key: const Key('capital-back'), onPressed: _busy ? null : () => setState(() => _review = false), child: const Text(Words.noGoBack)),
      ];

  List<Widget> _doneView() => [
        const Text(Words.limitChanged, key: Key('capital-done'), style: TextStyle(fontSize: 24, fontWeight: FontWeight.w800, color: Palette.good)),
        const SizedBox(height: 8),
        const Text(Words.nextRunNote, style: TextStyle(fontSize: 16)),
        const SizedBox(height: 20),
        FilledButton(key: const Key('capital-close'), onPressed: () => Navigator.of(context).pop(true), child: const Text(Words.back)),
      ];
}
