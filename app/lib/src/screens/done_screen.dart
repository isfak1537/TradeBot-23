import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';

/// Shows what the server saved, and what is left to do today.
class DoneScreen extends StatefulWidget {
  const DoneScreen({super.key, required this.saved, required this.paper});

  final Order saved;
  final bool paper;

  @override
  State<DoneScreen> createState() => _DoneScreenState();
}

class _DoneScreenState extends State<DoneScreen> {
  MarketHome? _market;
  int? _remaining;
  int? _holdings;
  Problem? _problem;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  Future<void> _load() async {
    final api = SessionScope.of(context).api;
    final data = await guard(context, () async => (await api.home(), await api.orders(state: 'waiting'), await api.positions(market: widget.saved.market)), (p) {
      if (mounted) setState(() => _problem = p);
    });
    if (!mounted || data == null) return;
    setState(() {
      _market = data.$1.where((m) => m.market == widget.saved.market).firstOrNull;
      _remaining = data.$2.where((o) => o.canAnswer && !o.lowBalance).length;
      _holdings = data.$3.length;
    });
  }

  @override
  Widget build(BuildContext context) {
    final s = widget.saved;
    final title = _remaining == null ? Words.saved : (_remaining! > 0 ? Words.doneMore : Words.doneAll);
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(padding: const EdgeInsets.fromLTRB(16, 24, 16, 24), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Padding(padding: const EdgeInsets.fromLTRB(4, 0, 4, 12), child: Text(title, key: const Key('done-title'), style: const TextStyle(fontSize: 32, fontWeight: FontWeight.w700, height: 1.2))),
          if (widget.paper) const PaperBanner(),
          Container(
            key: const Key('done-order'),
            padding: const EdgeInsets.all(20),
            decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(20)),
            child: Row(children: [
              const Icon(Icons.check, color: Palette.good, size: 28),
              const SizedBox(width: 12),
              Expanded(
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(s.symbol, style: const TextStyle(fontSize: 25, fontWeight: FontWeight.w700)),
                  if (s.filledPrice != null) Text(Words.savedLine('${qtyText(s.filledQty)}${s.isCoin ? ' ${Words.coinsUnit}' : Words.countUnit}', s.isCoin ? coinPrice(s.filledPrice!) : price(s.filledPrice!)), style: const TextStyle(fontSize: 17, color: Palette.muted)),
                ]),
              ),
              if (s.filledPrice != null) Text(s.isCoin ? moneyExact(s.currency, s.filledQty * s.filledPrice!) : money(s.currency, s.filledQty * s.filledPrice!), style: const TextStyle(fontSize: 22, fontWeight: FontWeight.w600)),
            ]),
          ),
          if (_problem != null) Padding(padding: const EdgeInsets.only(top: 20), child: ProblemBox(problem: _problem!)),
          if (_market != null) ...[
            const SizedBox(height: 20),
            Row(children: [
              Expanded(child: _Figure(const Key('done-cash'), Words.cash, money(_market!.currency, _market!.cash))),
              Expanded(child: _Figure(const Key('done-holdings'), Words.holdings, '$_holdings${Words.companies}')),
            ]),
          ],
          const SizedBox(height: 28),
          FilledButton(
            key: const Key('done-next'),
            onPressed: () => Navigator.of(context).popUntil((r) => r.isFirst),
            child: Text((_remaining ?? 0) > 0 ? Words.doneNext : Words.doneBack),
          ),
        ])),
      ),
    );
  }
}

class _Figure extends StatelessWidget {
  const _Figure(this.figureKey, this.label, this.value);

  final Key figureKey;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Column(key: figureKey, crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text(label, style: const TextStyle(fontSize: 16, color: Palette.muted)),
        Text(value, style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w700)),
      ]);
}
