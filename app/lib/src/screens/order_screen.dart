import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';
import '../parts.dart';
import 'confirm_screen.dart';
import 'skip_screen.dart';

/// One order and why the bot suggests it. The reason and the news come from the server, in the server's words.
class OrderScreen extends StatefulWidget {
  const OrderScreen({super.key, required this.orderId, required this.paper});

  final String orderId;
  final bool paper;

  @override
  State<OrderScreen> createState() => _OrderScreenState();
}

class _OrderScreenState extends State<OrderScreen> {
  Order? _order;
  Problem? _problem;
  int _ticket = 0; // the newest load wins
  Session? _session;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _load());
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final session = SessionScope.of(context);
    if (!identical(session, _session)) {
      _session?.resumes.removeListener(_onResume);
      _session = session..resumes.addListener(_onResume);
    }
  }

  @override
  void dispose() {
    _session?.resumes.removeListener(_onResume);
    super.dispose();
  }

  void _onResume() {
    if (mounted) _load(); // the order may have changed while the app was away
  }

  Future<void> _load() async {
    final ticket = ++_ticket;
    setState(() {
      _order = null;
      _problem = null;
    });
    final api = SessionScope.of(context).api;
    final order = await guard(context, () => api.order(widget.orderId), (p) {
      if (mounted && ticket == _ticket) setState(() => _problem = p);
    });
    if (mounted && ticket == _ticket && order != null) setState(() => _order = order);
  }

  @override
  Widget build(BuildContext context) {
    final o = _order;
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(padding: const EdgeInsets.fromLTRB(16, 8, 16, 24), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const BackLabel('আজ'),
          if (o == null && _problem == null) const Padding(padding: EdgeInsets.only(top: 80), child: Center(child: CircularProgressIndicator())),
          if (_problem != null) Padding(padding: const EdgeInsets.only(top: 40), child: ProblemBox(problem: _problem!, onRetry: _problem == Problem.notFound ? null : _load)),
          if (o != null) ..._content(o),
        ])),
      ),
    );
  }

  List<Widget> _content(Order o) {
    final guide = o.isBuy ? o.suggestedQty * (o.oneShareCost ?? o.lastClose) : o.suggestedQty * o.lastClose;
    return [
      const Padding(padding: EdgeInsets.fromLTRB(4, 0, 4, 12), child: Text(Words.orderTitle, style: TextStyle(fontSize: 27, fontWeight: FontWeight.w700, height: 1.25))),
      if (widget.paper) const PaperBanner(),
      if (o.newsNotChecked) const NewsNotCheckedNote(),
      Container(
        padding: const EdgeInsets.all(20),
        decoration: BoxDecoration(color: Palette.orderCard, borderRadius: BorderRadius.circular(20)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(o.isBuy ? Words.buy : Words.sell, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
          Text(o.symbol, style: const TextStyle(fontSize: 44, fontWeight: FontWeight.w800, height: 1.05)),
          Text('${o.suggestedQty}${Words.sharesUnit}', style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w600)),
          if (o.lowBalance) ...[
            const SizedBox(height: 8),
            const Text(Words.lowBalance, style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: Palette.danger)),
            if (o.oneShareCost != null) Text('${Words.oneShareCost}: ${moneyExact(o.currency, o.oneShareCost!)}', style: const TextStyle(fontSize: 17)),
            if (o.available != null) Text('${Words.available}: ${money(o.currency, o.available!)}', style: const TextStyle(fontSize: 17)),
          ],
          const Divider(height: 28, thickness: 2, color: Color(0x8012263F)),
          Row(children: [
            _Fact(Words.when, Words.dayMonth(DateTime.parse(o.tradeDate))),
            _Fact(Words.lastClose, price(o.lastClose)),
            if (!o.lowBalance) _Fact(o.isBuy ? Words.costAbout : Words.getAbout, money(o.currency, guide)),
          ]),
        ]),
      ),
      if (o.reason != null) ...[
        const Padding(padding: EdgeInsets.fromLTRB(4, 22, 4, 4), child: Text(Words.why, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700))),
        Padding(padding: const EdgeInsets.symmetric(horizontal: 4), child: Text(o.reason!, style: const TextStyle(fontSize: 17, height: 1.45))),
      ],
      if (o.newsReason != null || o.news.isNotEmpty) ...[
        const Padding(padding: EdgeInsets.fromLTRB(4, 18, 4, 4), child: Text(Words.newsNote, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700))),
        if (o.newsReason != null) Padding(padding: const EdgeInsets.symmetric(horizontal: 4), child: Text(o.newsReason!, style: const TextStyle(fontSize: 17, height: 1.45))),
        for (final n in o.news) ...[
          Padding(padding: const EdgeInsets.fromLTRB(4, 4, 4, 0), child: Text(n.headline, style: const TextStyle(fontSize: 16, color: Palette.muted))),
          SourceLink(n.url),
        ],
      ],
      if (o.suggestion != null) ClaudeBox(suggestion: o.suggestion!),
      const SizedBox(height: 24),
      ..._actions(o),
    ];
  }

  List<Widget> _actions(Order o) {
    if (o.blocked) return [_Note(Words.blockedNote)];
    if (!o.needsConfirm) return [_Note(Words.botSendsNote)];
    if (o.state != 'waiting') return [_Note(Words.alreadyAnswered)];
    return [
      FilledButton(
        key: const Key('order-confirm'),
        onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => ConfirmScreen(order: o, paper: widget.paper))),
        child: const Text(Words.confirmOrder),
      ),
      const SizedBox(height: 10),
      OutlinedButton(
        key: const Key('order-skip'),
        onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => SkipScreen(order: o, paper: widget.paper))),
        child: const Text(Words.skipOrder),
      ),
    ];
  }
}

class _Fact extends StatelessWidget {
  const _Fact(this.label, this.value);

  final String label;
  final String value;

  @override
  Widget build(BuildContext context) => Expanded(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(label, style: const TextStyle(fontSize: 15)),
          Text(value, style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w700)),
        ]),
      );
}

class _Note extends StatelessWidget {
  const _Note(this.text);

  final String text;

  @override
  Widget build(BuildContext context) => Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(14)),
        child: Text(text, style: const TextStyle(fontSize: 17)),
      );
}
