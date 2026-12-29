import 'package:material_ui/material_ui.dart';

import '../models.dart';
import '../parts.dart';
import '../strings.dart';
import '../widgets.dart';

/// News for the whole market first, then news for each share.
class NewsScreen extends StatelessWidget {
  const NewsScreen({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Column(children: [
            const Align(alignment: Alignment.centerLeft, child: Padding(padding: EdgeInsets.only(left: 8, top: 8), child: BackLabel(Words.tabToday))),
            const Padding(padding: EdgeInsets.fromLTRB(20, 0, 20, 8), child: Align(alignment: Alignment.centerLeft, child: Text(Words.newsTitle, style: TextStyle(fontSize: 32, fontWeight: FontWeight.w800)))),
            Expanded(
              child: Loader<List<NewsItem>>(
                load: (api) => api.news(),
                builder: (context, items, _) {
                  final wide = items.where((n) => n.symbol == null).toList();
                  final symbols = <String>[];
                  for (final n in items) {
                    if (n.symbol != null && !symbols.contains('${n.market}/${n.symbol}')) symbols.add('${n.market}/${n.symbol}');
                  }
                  return ScrollPage(children: [
                    if (items.isEmpty) const Padding(key: Key('no-news'), padding: EdgeInsets.all(8), child: Text(Words.noItems)),
                    if (wide.isNotEmpty) ...[
                      const Padding(padding: EdgeInsets.fromLTRB(4, 8, 4, 8), child: Text(Words.marketNews, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700))),
                      for (final n in wide) NewsTile(item: n),
                    ],
                    if (symbols.isNotEmpty) ...[
                      const Padding(padding: EdgeInsets.fromLTRB(4, 16, 4, 8), child: Text(Words.sharesNews, style: TextStyle(fontSize: 20, fontWeight: FontWeight.w700))),
                      for (final key in symbols) ...[
                        Padding(padding: const EdgeInsets.fromLTRB(4, 4, 4, 6), child: Text(key.split('/').last, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800))),
                        for (final n in items.where((n) => '${n.market}/${n.symbol}' == key)) NewsTile(item: n),
                      ],
                    ],
                  ]);
                },
              ),
            ),
          ]),
        ),
      );
}
