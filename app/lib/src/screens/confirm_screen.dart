import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';
import 'done_screen.dart';

// The most the server accepts for a quantity or a price. The server checks again.
const _maxValue = 1000000000;
final _wholeNumber = RegExp(r'^\d{1,10}$');
final _decimal = RegExp(r'^\d{1,10}(\.\d{1,4})?$');
final _coinQty = RegExp(r'^\d{1,10}(\.\d{1,6})?$'); // crypto: up to 6 decimals (docs/API.md)
final _coinPrice = RegExp(r'^\d{1,10}(\.\d{1,8})?$');

num? _parseQty(String text, {required bool coin}) {
  final t = latinDigits(text.trim());
  if (coin) {
    if (!_coinQty.hasMatch(t)) return null;
    final v = num.parse(t); // whole stays an int, a fraction is a double
    return (v > 0 && v <= _maxValue) ? v : null;
  }
  if (!_wholeNumber.hasMatch(t)) return null;
  final v = int.parse(t);
  return (v >= 1 && v <= _maxValue) ? v : null;
}

double? _parsePrice(String text, {required bool coin}) {
  final t = latinDigits(text.trim());
  if (!(coin ? _coinPrice : _decimal).hasMatch(t)) return null;
  final v = double.parse(t);
  return (v > 0 && v <= _maxValue) ? v : null;
}

/// "What price, how many did you get?" The client types what the broker app shows.
class ConfirmScreen extends StatefulWidget {
  const ConfirmScreen({super.key, required this.order, required this.paper});

  final Order order;
  final bool paper;

  @override
  State<ConfirmScreen> createState() => _ConfirmScreenState();
}

class _ConfirmScreenState extends State<ConfirmScreen> {
  late final TextEditingController _qty;
  late final TextEditingController _price;
  bool _busy = false;
  String? _error;

  Order get o => widget.order;

  @override
  void initState() {
    super.initState();
    if (o.isCoin) {
      // The exact suggested quantity; empty when the bot suggests none, so nothing is guessed.
      _qty = TextEditingController(text: o.suggestedQty > 0 ? qtyText(o.suggestedQty) : '');
      _price = TextEditingController(text: coinPrice(o.lastClose));
    } else {
      final planned = o.suggestedQty.toInt();
      _qty = TextEditingController(text: '${planned < 1 ? 1 : planned}');
      _price = TextEditingController(text: price(o.lastClose));
    }
    _qty.addListener(_changed);
    _price.addListener(_changed);
  }

  @override
  void dispose() {
    _qty.dispose();
    _price.dispose();
    super.dispose();
  }

  void _changed() => setState(() => _error = null);

  void _stepQty(int by) {
    final now = _parseQty(_qty.text, coin: false) as int? ?? 1;
    _qty.text = '${(now + by).clamp(1, _maxValue)}';
  }

  void _stepPrice(int paisa) {
    final now = ((_parsePrice(_price.text, coin: false) ?? 0) * 100).round();
    _price.text = ((now + paisa).clamp(0, _maxValue * 100) / 100).toStringAsFixed(2);
  }

  /// The fee, as the server reported it for one share. No fee number is written in the app.
  double get _feeRatio => (o.isBuy && !o.isCoin && o.oneShareCost != null && o.lastClose > 0) ? o.oneShareCost! / o.lastClose : 1.0;

  Future<void> _save() async {
    if (_busy) return; // a double tap sends one request
    final qty = _parseQty(_qty.text, coin: o.isCoin);
    final p = _parsePrice(_price.text, coin: o.isCoin);
    if (qty == null) {
      setState(() => _error = o.isCoin ? Words.badCoinQty : Words.badQty);
      return;
    }
    if (p == null) {
      setState(() => _error = Words.badPrice);
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = SessionScope.of(context).api;
    final saved = await guard(context, () => api.confirmFilled(o.id, qty, p), (problem) {
      if (mounted) setState(() => _error = ProblemBox.text(problem));
    });
    if (!mounted) return;
    if (saved == null) {
      setState(() => _busy = false);
      return;
    }
    // Back goes to Main, not to the order that is now answered.
    Navigator.of(context).pushAndRemoveUntil(MaterialPageRoute<void>(builder: (_) => DoneScreen(saved: saved, paper: widget.paper)), (r) => r.isFirst);
  }

  @override
  Widget build(BuildContext context) {
    final qty = _parseQty(_qty.text, coin: o.isCoin);
    final p = _parsePrice(_price.text, coin: o.isCoin);
    final total = (qty != null && p != null) ? qty * p * _feeRatio : null;
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          BackLabel(o.symbol),
          const Padding(padding: EdgeInsets.fromLTRB(4, 4, 4, 0), child: Text(Words.confirmTitle, style: TextStyle(fontSize: 32, fontWeight: FontWeight.w700, height: 1.2))),
          const Padding(padding: EdgeInsets.fromLTRB(4, 6, 4, 14), child: Text(Words.confirmHelp, style: TextStyle(fontSize: 17, color: Palette.muted))),
          if (widget.paper) const PaperBanner(),
          if (o.newsNotChecked) const NewsNotCheckedNote(),
          _Stepper(steps: !o.isCoin, label: Words.priceLabel(o.currency), fieldKey: 'price-field', controller: _price, minusKey: 'price-down', plusKey: 'price-up', minusLabel: Words.priceMinus, plusLabel: Words.pricePlus, onMinus: () => _stepPrice(-10), onPlus: () => _stepPrice(10), decimal: true),
          const SizedBox(height: 18),
          _Stepper(steps: !o.isCoin, label: o.isCoin ? Words.coinQtyLabel : Words.qtyLabel, fieldKey: 'qty-field', controller: _qty, minusKey: 'qty-down', plusKey: 'qty-up', minusLabel: Words.qtyMinus, plusLabel: Words.qtyPlus, onMinus: () => _stepQty(-1), onPlus: () => _stepQty(1), decimal: o.isCoin),
          const Divider(height: 36, color: Palette.line),
          Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
            Expanded(child: Text(o.isBuy ? Words.totalCost : Words.totalGet, style: const TextStyle(fontSize: 17))),
            const SizedBox(width: 12),
            Text(total == null ? '—' : o.isCoin ? moneyExact(o.currency, total) : money(o.currency, total), key: const Key('total'), style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w700)),
          ]),
          Padding(padding: const EdgeInsets.only(top: 4), child: Text(_note(qty, total), style: const TextStyle(fontSize: 16, color: Palette.muted))),
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 14), child: Text(_error!, key: const Key('confirm-error'), style: const TextStyle(fontSize: 17, color: Palette.danger))),
          const SizedBox(height: 20),
          FilledButton(key: const Key('confirm-save'), onPressed: _busy ? null : _save, child: Text(_busy ? '…' : Words.save)),
        ])),
      ),
    );
  }

  String _note(num? qty, double? total) {
    if (o.isCoin) return Words.withoutFee;
    final planned = o.suggestedQty;
    if (qty == null || total == null || planned <= 0) return '';
    if (qty < planned) return Words.fewerShares(planned - qty, sell: !o.isBuy);
    if (!o.isBuy || o.oneShareCost == null) return '';
    final expected = planned * o.oneShareCost!;
    final diff = (total - expected).round();
    return diff == 0 ? Words.exactlyAsPlanned : Words.asPlanned(money(o.currency, expected), money(o.currency, diff.abs()), diff > 0);
  }
}

class _Stepper extends StatelessWidget {
  const _Stepper({
    required this.label,
    required this.fieldKey,
    required this.controller,
    required this.minusKey,
    required this.plusKey,
    required this.minusLabel,
    required this.plusLabel,
    required this.onMinus,
    required this.onPlus,
    required this.decimal,
    required this.steps,
  });

  final String label;
  final String fieldKey;
  final TextEditingController controller;
  final String minusKey;
  final String plusKey;
  final String minusLabel;
  final String plusLabel;
  final VoidCallback onMinus;
  final VoidCallback onPlus;
  final bool decimal;
  final bool steps; // the plus and minus buttons

  @override
  Widget build(BuildContext context) => Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Padding(padding: const EdgeInsets.only(bottom: 6, left: 4), child: Text(label, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600))),
        Container(
          height: 76,
          decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
          child: Row(children: [
            if (steps) IconButton(key: Key(minusKey), tooltip: minusLabel, iconSize: 28, onPressed: onMinus, icon: const Icon(Icons.remove)),
            Expanded(
              child: TextField(
                key: Key(fieldKey),
                controller: controller,
                textAlign: TextAlign.center,
                keyboardType: TextInputType.numberWithOptions(decimal: decimal),
                autocorrect: false,
                enableSuggestions: false,
                style: const TextStyle(fontSize: 38, fontWeight: FontWeight.w700),
                decoration: const InputDecoration(border: InputBorder.none),
              ),
            ),
            if (steps) IconButton(key: Key(plusKey), tooltip: plusLabel, iconSize: 28, onPressed: onPlus, icon: const Icon(Icons.add)),
          ]),
        ),
      ]);
}
