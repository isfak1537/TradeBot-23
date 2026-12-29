import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';
import '../parts.dart';
import 'news_screen.dart';
import 'order_screen.dart';

class MainScreen extends StatefulWidget {
  const MainScreen({super.key, required this.onLogout});

  final VoidCallback onLogout;

  @override
  State<MainScreen> createState() => _MainScreenState();
}

class _MainScreenState extends State<MainScreen> {
  List<MarketHome>? _markets;
  List<Order>? _orders;
  List<Order>? _answered;
  Problem? _problem;
  bool _loading = true;
  int _ticket = 0; // the newest load wins, so a slow old answer can never replace a newer one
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
    if (mounted) _load();
  }

  Future<void> _load() async {
    final ticket = ++_ticket;
    // Old data is removed first, so a failed refresh can never leave it on the screen looking new.
    setState(() {
      _loading = true;
      _problem = null;
      _markets = null;
      _orders = null;
      _answered = null;
    });
    final api = SessionScope.of(context).api;
    final result = await guard(context, () async => (await api.home(), await api.orders(state: 'waiting'), await api.orders(state: 'filled')), (p) {
      if (mounted && ticket == _ticket) setState(() => _problem = p);
    });
    if (!mounted || ticket != _ticket) return;
    setState(() {
      _loading = false;
      if (result != null) {
        _markets = result.$1;
        _orders = result.$2;
        // Only the client's own answers can be taken back. Newest day first, and a short list.
        _answered = ([for (final o in result.$3) if (o.needsConfirm) o]..sort((a, b) => b.tradeDate.compareTo(a.tradeDate))).take(10).toList();
      }
    });
  }

  Future<void> _open(Order o) async {
    final paper = isPaper(_markets ?? const [], o.market);
    await Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => OrderScreen(orderId: o.id, paper: paper)));
    if (mounted) _load(); // whatever happened there, ask the server again
  }

  @override
  Widget build(BuildContext context) {
    final session = SessionScope.of(context);
    return Scaffold(
      body: SafeArea(
        child: SingleChildScrollView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 24), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Expanded(child: Text(Words.dateLine(session.now()), style: const TextStyle(fontSize: 17, color: Palette.muted))),
            IconButton(key: const Key('refresh'), tooltip: Words.refresh, onPressed: _loading ? null : _load, icon: const Icon(Icons.refresh)),
            const StopButton(),
            ValueListenableBuilder<bool>(
              valueListenable: session.loggingOut,
              builder: (context, waiting, _) => IconButton(
                key: const Key('logout'),
                tooltip: Words.logout,
                onPressed: waiting ? null : widget.onLogout,
                icon: waiting
                    ? const SizedBox(key: Key('logout-waiting'), width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5))
                    : const Icon(Icons.logout),
              ),
            ),
          ]),
          if (_loading) const Padding(padding: EdgeInsets.only(top: 80), child: Center(child: CircularProgressIndicator())),
          if (_problem != null) Padding(padding: const EdgeInsets.only(top: 60), child: ProblemBox(problem: _problem!, onRetry: _load)),
          if (_markets != null && _orders != null) ..._content(_markets!, _orders!, _answered ?? const []),
        ])),
      ),
    );
  }

  List<Widget> _content(List<MarketHome> markets, List<Order> orders, List<Order> answered) {
    final answerable = orders.where((o) => o.canAnswer && !o.lowBalance).toList();
    final low = orders.where((o) => o.canAnswer && o.lowBalance).toList();
    final blocked = orders.where((o) => o.state == 'waiting' && o.blocked).toList();
    return [
      Padding(
        padding: const EdgeInsets.fromLTRB(4, 8, 4, 12),
        child: Text(answerable.isEmpty ? Words.noOrders : Words.mainTitle(answerable.length),
            style: const TextStyle(fontSize: 30, fontWeight: FontWeight.w700, height: 1.2)),
      ),
      if (markets.any((m) => m.paper)) const PaperBanner(),
      RunInfo(markets: markets),
      if (answerable.isNotEmpty) _OrderList(orders: answerable, onTap: _open),
      if (low.isNotEmpty) ...[
        for (final o in low) _LowBalanceCard(order: o, onTap: () => _open(o)),
      ],
      if (blocked.isNotEmpty) ...[
        const Padding(padding: EdgeInsets.fromLTRB(4, 20, 4, 6), child: Text(Words.blockedTitle, style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700))),
        for (final o in blocked) _BlockedRow(order: o, onTap: () => _open(o)),
      ],
      if (answered.isNotEmpty) ...[
        const Padding(padding: EdgeInsets.fromLTRB(4, 20, 4, 6), child: Text(Words.answeredTitle, style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700))),
        for (final o in answered) _AnsweredRow(order: o, onTap: () => _open(o)),
      ],
      const SizedBox(height: 12),
      OutlinedButton(
        key: const Key('open-news'),
        onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const NewsScreen())),
        child: const Text(Words.openNews),
      ),
      const SizedBox(height: 16),
      for (final m in markets) _MarketRow(market: m),
    ];
  }
}

class _AnsweredRow extends StatelessWidget {
  const _AnsweredRow({required this.order, required this.onTap});

  final Order order;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(top: 8),
        decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16), border: Border.all(color: Palette.orderCard, width: 2)),
        child: InkWell(
          key: Key('answered-${order.id}'),
          borderRadius: BorderRadius.circular(16),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(16, 12, 12, 12),
            child: Row(children: [
              Expanded(child: Text('${order.isBuy ? Words.buy : Words.sell}  ${order.symbol}', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700))),
              Text(qtyText(order.filledQty), style: const TextStyle(fontSize: 18)),
              const Icon(Icons.chevron_right),
            ]),
          ),
        ),
      );
}

class _OrderList extends StatelessWidget {
  const _OrderList({required this.orders, required this.onTap});

  final List<Order> orders;
  final void Function(Order) onTap;

  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(top: 12),
        decoration: BoxDecoration(color: Palette.orderCard, borderRadius: BorderRadius.circular(20)),
        child: Column(children: [
          for (var i = 0; i < orders.length; i++) ...[
            if (i > 0) const Divider(height: 2, thickness: 2, indent: 20, endIndent: 20, color: Color(0x8012263F)),
            _OrderRow(order: orders[i], onTap: () => onTap(orders[i])),
          ],
        ]),
      );
}

class _OrderRow extends StatelessWidget {
  const _OrderRow({required this.order, required this.onTap});

  final Order order;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final guide = order.guide;
    return InkWell(
      key: Key('order-${order.id}'),
      borderRadius: BorderRadius.circular(20),
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(20, 16, 16, 16),
        child: Row(children: [
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(order.isBuy ? Words.buy : Words.sell, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
              Text(order.symbol, style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w800, height: 1.15)),
              Text('${Words.aboutAmount} ${order.isCoin ? moneyExact(order.currency, guide) : money(order.currency, guide)}', style: const TextStyle(fontSize: 16)),
            ]),
          ),
          Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
            Text(qtyText(order.suggestedQty), style: const TextStyle(fontSize: 36, fontWeight: FontWeight.w700, height: 1)),
            Text(order.isCoin ? Words.coinsUnit : Words.sharesUnit, style: const TextStyle(fontSize: 16)),
          ]),
          const Icon(Icons.chevron_right),
        ]),
      ),
    );
  }
}

class _LowBalanceCard extends StatelessWidget {
  const _LowBalanceCard({required this.order, required this.onTap});

  final Order order;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => Container(
        margin: const EdgeInsets.only(top: 16),
        decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(20), border: Border.all(color: Palette.orderCard, width: 2)),
        child: InkWell(
          key: Key('low-balance-${order.id}'),
          borderRadius: BorderRadius.circular(20),
          onTap: onTap,
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Text(Words.lowBalance, style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: Palette.danger)),
              Text(order.symbol, style: const TextStyle(fontSize: 26, fontWeight: FontWeight.w800)),
              const SizedBox(height: 4),
              if (order.oneShareCost != null) Text('${order.isCoin ? Words.smallestOrder : Words.oneShareCost}: ${moneyExact(order.currency, order.oneShareCost!)}', style: const TextStyle(fontSize: 17)),
              if (order.available != null) Text('${Words.available}: ${money(order.currency, order.available!)}', style: const TextStyle(fontSize: 17)),
              const SizedBox(height: 6),
              const Text(Words.lowBalanceHelp, style: TextStyle(fontSize: 15, color: Palette.muted)),
            ]),
          ),
        ),
      );
}

class _BlockedRow extends StatelessWidget {
  const _BlockedRow({required this.order, required this.onTap});

  final Order order;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) => InkWell(
        key: Key('blocked-${order.id}'),
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 10),
          child: Row(children: [
            Text(order.isBuy ? Words.buy : Words.sell, style: const TextStyle(color: Palette.muted)),
            const SizedBox(width: 10),
            Expanded(child: Text(order.symbol, style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w700))),
            const Icon(Icons.chevron_right, color: Palette.muted),
          ]),
        ),
      );
}

class _MarketRow extends StatelessWidget {
  const _MarketRow({required this.market});

  final MarketHome market;

  @override
  Widget build(BuildContext context) {
    final up = market.changePct >= 0;
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
      child: Row(children: [
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(Words.marketName(market.market), style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
            Text(Words.modeLabel(market.mode), style: const TextStyle(fontSize: 15, color: Palette.muted)),
          ]),
        ),
        Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
          Text('${Words.totalValue} ${money(market.currency, market.value)}', style: const TextStyle(fontSize: 16)),
          Text('${up ? '+' : ''}${market.changePct.toStringAsFixed(2)}%', style: TextStyle(fontSize: 16, color: up ? Palette.good : Palette.danger, fontWeight: FontWeight.w600)),
        ]),
      ]),
    );
  }
}
