import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'format.dart';
import 'links.dart';
import 'models.dart';
import 'screens/stop_screen.dart';
import 'session.dart';
import 'strings.dart';
import 'theme.dart';
import 'widgets.dart';

/// Loads something from the server and shows it. Used by every screen that only reads.
/// - The old data is removed first on every load, so a failed load never leaves it looking new.
/// - It loads again when the app comes back to the front.
/// - The newest load wins: a slow old answer is thrown away.
class Loader<T> extends StatefulWidget {
  const Loader({super.key, required this.load, required this.builder});

  final Future<T> Function(ApiClient api) load;
  final Widget Function(BuildContext context, T data, Future<void> Function() reload) builder;

  @override
  State<Loader<T>> createState() => _LoaderState<T>();
}

class _LoaderState<T> extends State<Loader<T>> {
  T? _data;
  bool _has = false;
  Problem? _problem;
  bool _loading = true;
  int _ticket = 0;
  Session? _session;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _load();
    });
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
    setState(() {
      _data = null;
      _has = false;
      _problem = null;
      _loading = true;
    });
    final api = SessionScope.of(context).api;
    final result = await guard<T>(context, () => widget.load(api), (p) {
      if (mounted && ticket == _ticket) setState(() => _problem = p);
    });
    if (!mounted || ticket != _ticket) return;
    setState(() {
      _loading = false;
      if (result != null) {
        _data = result;
        _has = true;
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    if (_loading) return const Padding(padding: EdgeInsets.only(top: 80), child: Center(child: CircularProgressIndicator()));
    if (_problem != null) return Padding(padding: const EdgeInsets.only(top: 60, left: 16, right: 16), child: ProblemBox(problem: _problem!, onRetry: _load));
    if (!_has) return const SizedBox.shrink();
    return widget.builder(context, _data as T, _load);
  }
}

/// The page body of a screen that scrolls.
class ScrollPage extends StatelessWidget {
  const ScrollPage({super.key, required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) => SingleChildScrollView(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 24),
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: children),
      );
}

/// The title of a tab and the Stop button, which is on every tab.
class TabHeader extends StatelessWidget {
  const TabHeader(this.title, {super.key, this.extra = const []});

  final String title;
  final List<Widget> extra;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(20, 12, 8, 4),
        child: Row(children: [
          Expanded(child: Text(title, style: const TextStyle(fontSize: 28, fontWeight: FontWeight.w800))),
          ...extra,
          const StopButton(),
        ]),
      );
}

class StopButton extends StatelessWidget {
  const StopButton({super.key});

  @override
  Widget build(BuildContext context) => TextButton(
        key: const Key('stop-button'),
        onPressed: () async {
          final session = SessionScope.of(context);
          await Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => const StopScreen()));
          // Stop cancels waiting orders: the tab underneath must ask the server again, not show them.
          session.resumes.value++;
        },
        style: TextButton.styleFrom(foregroundColor: Palette.danger, textStyle: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700)),
        child: const Text(Words.stopButton),
      );
}

/// One chip for each market, when there is more than one.
class MarketPicker extends StatelessWidget {
  const MarketPicker({super.key, required this.markets, required this.selected, required this.onChanged});

  final List<MarketHome> markets;
  final String selected;
  final void Function(String) onChanged;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
        child: Wrap(spacing: 8, children: [
          for (final m in markets)
            ChoiceChip(
              key: Key('market-${m.market}'),
              label: Text(Words.marketName(m.market), style: const TextStyle(fontSize: 16)),
              selected: m.market == selected,
              onSelected: (_) => onChanged(m.market),
            ),
        ]),
      );
}

/// A screen with one market at a time (Result, Safety). The chips choose the market.
class PerMarket<T> extends StatefulWidget {
  const PerMarket({super.key, required this.load, required this.builder});

  final Future<T> Function(ApiClient api, String market) load;
  final Widget Function(BuildContext context, MarketHome market, T data, Future<void> Function() reload) builder;

  @override
  State<PerMarket<T>> createState() => _PerMarketState<T>();
}

class _PerMarketState<T> extends State<PerMarket<T>> {
  String? _market;

  @override
  Widget build(BuildContext context) => Loader<List<MarketHome>>(
        load: (api) => api.home(),
        builder: (context, markets, _) {
          if (markets.isEmpty) return const Padding(padding: EdgeInsets.all(24), child: Text(Words.noItems));
          final selected = markets.firstWhere((m) => m.market == _market, orElse: () => markets.first);
          return Column(children: [
            if (markets.length > 1) MarketPicker(markets: markets, selected: selected.market, onChanged: (m) => setState(() => _market = m)),
            Expanded(
              child: Loader<T>(
                key: ValueKey(selected.market),
                load: (api) => widget.load(api, selected.market),
                builder: (context, data, reload) => widget.builder(context, selected, data, reload),
              ),
            ),
          ]);
        },
      );
}

/// A link to the source. It opens in the browser, and only when it is a plain https address.
class SourceLink extends StatelessWidget {
  const SourceLink(this.url, {super.key});

  final String? url;

  @override
  Widget build(BuildContext context) {
    if (safeLink(url) == null) return const SizedBox.shrink(); // a link that is not plain https is not offered
    return Align(
      alignment: Alignment.centerLeft,
      child: TextButton.icon(
        key: Key('link-$url'),
        onPressed: () async {
          final messenger = ScaffoldMessenger.of(context);
          final opened = await SessionScope.of(context).open(url);
          if (!opened) messenger.showSnackBar(const SnackBar(content: Text(Words.linkFailed)));
        },
        icon: const Icon(Icons.open_in_new, size: 18),
        label: const Text(Words.readSource, style: TextStyle(fontSize: 16)),
      ),
    );
  }
}

/// Claude's opinion on one order. For the client to read: it never changes an order.
class ClaudeBox extends StatelessWidget {
  const ClaudeBox({super.key, required this.suggestion});

  final ClaudeSuggestion suggestion;

  @override
  Widget build(BuildContext context) => Container(
        key: const Key('claude-box'),
        width: double.infinity,
        margin: const EdgeInsets.only(top: 18),
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const Text(Words.claudeLabel, style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
          const SizedBox(height: 4),
          Text(Words.stance(suggestion.stance), key: const Key('claude-stance'), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: Palette.muted)),
          const SizedBox(height: 6),
          Text(suggestion.text, style: const TextStyle(fontSize: 17, height: 1.45)),
          for (final u in suggestion.urls) SourceLink(u),
          const SizedBox(height: 4),
          const Text(Words.claudeNote, style: TextStyle(fontSize: 14, color: Palette.muted)),
        ]),
      );
}

/// One headline with its kind, date and source link.
class NewsTile extends StatelessWidget {
  const NewsTile({super.key, required this.item});

  final NewsItem item;

  @override
  Widget build(BuildContext context) {
    final color = switch (item.direction) { 'good' => Palette.good, 'bad' => Palette.danger, _ => Palette.muted };
    return Container(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        if (item.event != null || item.direction != null)
          Text(
            [if (item.event != null) Words.event(item.event!), if (item.direction != null) Words.direction(item.direction!)].join(' · '),
            style: TextStyle(fontSize: 14, fontWeight: FontWeight.w700, color: color),
          ),
        Text(item.headline, style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700, height: 1.3)),
        if (item.published != null) Text(item.published!, style: const TextStyle(fontSize: 14, color: Palette.muted)),
        SourceLink(item.url),
      ]),
    );
  }
}

/// When the bot last ran, and a warning for a run that failed, so old data never looks new (docs/API.md).
/// A stopped or halted market is said here too: a silent bot must never look like a quiet one.
/// The oldest run is shown, so a stale market never hides behind a fresh one.
class RunInfo extends StatelessWidget {
  const RunInfo({super.key, required this.markets});

  final List<MarketHome> markets;

  @override
  Widget build(BuildContext context) {
    // The oldest run is shown, so a stale market never hides behind a fresh one.
    final times = [for (final m in markets) DateTime.parse(m.lastRun.finishedAt)]..sort();
    final failed = markets.where((m) => !m.lastRun.ok).toList();
    String names(Iterable<MarketHome> list) => list.map((m) => Words.marketName(m.market)).join(', ');
    // Stop wins: it gives no sell order. A halt without Stop still asks to sell the held shares.
    final stopped = markets.where((m) => m.stopped);
    final halted = markets.where((m) => m.halted && !m.stopped);
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      if (halted.isNotEmpty) _SilentNotice(key: const Key('halted-notice'), title: Words.haltedNotice(names(halted)), body: Words.haltedSellYours),
      if (stopped.isNotEmpty) _SilentNotice(key: const Key('stopped-notice'), title: Words.stoppedNotice(names(stopped)), body: Words.silentSellsNothing),
      if (times.isNotEmpty)
        Padding(
          key: const Key('last-run'),
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 4),
          child: Text('${Words.lastRun}: ${dhakaTime(times.first.toIso8601String())}', style: const TextStyle(fontSize: 16, color: Palette.muted)),
        ),
      if (failed.isNotEmpty)
        Container(
          key: const Key('last-run-failed'),
          width: double.infinity,
          margin: const EdgeInsets.only(top: 8),
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(14), border: Border.all(color: Palette.danger, width: 2)),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text(Words.lastRunFailed, style: TextStyle(fontWeight: FontWeight.w700, color: Palette.danger, fontSize: 17)),
            for (final m in failed) Text('${Words.marketName(m.market)}: ${m.lastRun.message}'),
          ]),
        ),
    ]);
  }
}

/// Why these markets get no new buy signal, and what that means for the shares held.
class _SilentNotice extends StatelessWidget {
  const _SilentNotice({super.key, required this.title, required this.body});

  final String title;
  final String body;

  @override
  Widget build(BuildContext context) => Container(
        width: double.infinity,
        margin: const EdgeInsets.only(top: 8),
        padding: const EdgeInsets.all(12),
        decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(14), border: Border.all(color: Palette.danger, width: 2)),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: const TextStyle(fontWeight: FontWeight.w700, color: Palette.danger, fontSize: 18)),
          Text(body, style: const TextStyle(fontSize: 15)),
        ]),
      );
}
