import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../parts.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';

/// One share the client holds, and its news.
class ShareScreen extends StatelessWidget {
  const ShareScreen({super.key, required this.position, required this.market});

  final Position position;
  final MarketHome market;

  @override
  Widget build(BuildContext context) {
    final p = position;
    final up = p.profit >= 0;
    return Scaffold(
      body: SafeArea(
        child: ScrollPage(children: [
          BackLabel(Words.tabShares),
          Padding(padding: const EdgeInsets.fromLTRB(4, 0, 4, 8), child: Text(p.symbol, style: const TextStyle(fontSize: 36, fontWeight: FontWeight.w800))),
          if (market.paper) const PaperBanner(),
          RunInfo(markets: [market]),
          Container(
            padding: const EdgeInsets.all(18),
            decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(20)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              _Line(Words.lastClosePrice, unitPrice(p.currency, p.lastClose, coin: p.isCoin)),
              _Line(Words.boughtPrice, unitPrice(p.currency, p.avgPrice, coin: p.isCoin)),
              _Line(Words.youHold, '${qtyText(p.qty)}${p.isCoin ? ' ${Words.coinsUnit}' : Words.countUnit}'),
              _Line(Words.boughtOn, Words.dayMonth(DateTime.parse(p.boughtOn))),
              _Line(Words.profitLabel, '${up ? '+' : '−'}${moneyExact(p.currency, p.profit.abs())}', color: up ? Palette.good : Palette.danger),
              const Text(Words.beforeFees, style: TextStyle(fontSize: 14, color: Palette.muted)),
              if (p.sellSignal)
                const Padding(padding: EdgeInsets.only(top: 10), child: Text(Words.sellFromTomorrow, key: Key('sell-signal'), style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700, color: Palette.danger))),
            ]),
          ),
          const Padding(padding: EdgeInsets.fromLTRB(4, 22, 4, 8), child: Text(Words.shareNews, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700))),
          _ShareNews(market: p.market, symbol: p.symbol),
        ]),
      ),
    );
  }
}

class _ShareNews extends StatelessWidget {
  const _ShareNews({required this.market, required this.symbol});

  final String market;
  final String symbol;

  @override
  Widget build(BuildContext context) => Loader<List<NewsItem>>(
        load: (api) => api.news(market: market, symbol: symbol),
        builder: (context, items, _) => items.isEmpty
            ? const Padding(key: Key('share-no-news'), padding: EdgeInsets.all(4), child: Text(Words.noItems))
            : Column(children: [for (final n in items) NewsTile(item: n)]),
      );
}

class _Line extends StatelessWidget {
  const _Line(this.label, this.value, {this.color});

  final String label;
  final String value;
  final Color? color;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(children: [
          Expanded(child: Text(label, style: const TextStyle(fontSize: 16, color: Palette.muted))),
          Text(value, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: color)),
        ]),
      );
}
