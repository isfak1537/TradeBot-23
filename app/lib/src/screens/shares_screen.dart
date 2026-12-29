import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../parts.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';
import 'share_screen.dart';

/// The shares the client holds now, with the cash, from the server.
class SharesScreen extends StatelessWidget {
  const SharesScreen({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Column(children: [
            const TabHeader(Words.sharesTitle),
            Expanded(
              child: Loader<(List<MarketHome>, List<Position>)>(
                load: (api) async => (await api.home(), await api.positions()),
                builder: (context, data, _) => _Body(markets: data.$1, positions: data.$2),
              ),
            ),
          ]),
        ),
      );
}

class _Body extends StatelessWidget {
  const _Body({required this.markets, required this.positions});

  final List<MarketHome> markets;
  final List<Position> positions;

  @override
  Widget build(BuildContext context) => ScrollPage(children: [
        if (markets.any((m) => m.paper)) const PaperBanner(),
        RunInfo(markets: markets),
        for (final m in markets) ...[
          Padding(
            padding: const EdgeInsets.fromLTRB(4, 12, 4, 6),
            child: Row(children: [
              Expanded(child: Text(Words.marketName(m.market), style: const TextStyle(fontSize: 19, fontWeight: FontWeight.w800))),
              Text('${Words.inShares} ${money(m.currency, m.value)}', style: const TextStyle(fontSize: 15)),
            ]),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(4, 0, 4, 8),
            child: Text('${Words.cashLabel} ${money(m.currency, m.cash)}', style: const TextStyle(fontSize: 15, color: Palette.muted)),
          ),
          if (!positions.any((p) => p.market == m.market))
            Padding(key: Key('no-shares-${m.market}'), padding: const EdgeInsets.all(8), child: const Text(Words.noShares)),
          for (final p in positions.where((p) => p.market == m.market)) _Row(position: p, market: m),
        ],
      ]);
}

class _Row extends StatelessWidget {
  const _Row({required this.position, required this.market});

  final Position position;
  final MarketHome market;

  @override
  Widget build(BuildContext context) {
    final p = position;
    final up = p.profit >= 0;
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
      child: InkWell(
        key: Key('share-${p.market}-${p.symbol}'),
        borderRadius: BorderRadius.circular(16),
        onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => ShareScreen(position: p, market: market))),
        child: Padding(
          padding: const EdgeInsets.all(14),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(p.symbol, style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w800)),
                Text(Words.boughtAt('${qtyText(p.qty)}${p.isCoin ? ' ${Words.coinsUnit}' : Words.countUnit}', unitPrice(p.currency, p.avgPrice, coin: p.isCoin)), style: const TextStyle(fontSize: 15, color: Palette.muted)),
                if (p.sellSignal) Text(Words.sellFromTomorrow, key: Key('sell-signal-${p.symbol}'), style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w700, color: Palette.danger)),
              ]),
            ),
            Text('${up ? '+' : '−'}${money(p.currency, p.profit.abs())}', style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: up ? Palette.good : Palette.danger)),
            const Icon(Icons.chevron_right),
          ]),
        ),
      ),
    );
  }
}
