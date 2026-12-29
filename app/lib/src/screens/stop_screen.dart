import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../format.dart';
import '../models.dart';
import '../parts.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';

/// Stop silences the bot's buy and sell signals. It sells nothing. This screen asks first, shows the stopped state with
/// a 30 second undo, and takes the password to start again. After a stop by the loss limit (halted) it says so.
class StopScreen extends StatefulWidget {
  const StopScreen({super.key});

  @override
  State<StopScreen> createState() => _StopScreenState();
}

class _StopScreenState extends State<StopScreen> {
  final _password = TextEditingController();
  DateTime? _undoUntil;
  Timer? _undoTimer;
  bool _busy = false;
  String? _error;
  bool _errorFromStop = false; // a failed Stop shows under the Stop button, a failed resume or undo under the password field

  @override
  void dispose() {
    _undoTimer?.cancel();
    _password.dispose();
    super.dispose();
  }

  /// Runs one action, then loads the screen again. Only one action at a time.
  Future<void> _act(Future<void> Function(ApiClient api) action, Future<void> Function() reload, {bool fromStop = false}) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    final api = SessionScope.of(context).api;
    final ok = await guard<bool>(context, () async {
      await action(api);
      return true;
    }, (problem) {
      if (mounted) {
        setState(() {
          _error = ProblemBox.text(problem);
          _errorFromStop = fromStop;
        });
      }
    });
    if (!mounted) return;
    setState(() => _busy = false);
    if (ok == true) {
      _password.clear();
      await reload();
    } else if (problemWasPassword) {
      _password.clear();
    }
  }

  bool get problemWasPassword => _error == Words.wrongPassword;

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Loader<(List<MarketHome>, Map<String, Safety>)>(
            load: (api) async {
              final markets = await api.home();
              final halted = <String, Safety>{};
              for (final m in markets.where((m) => m.halted)) {
                halted[m.market] = await api.safety(m.market);
              }
              return (markets, halted);
            },
            builder: (context, data, reload) => ScrollPage(children: [
              const BackLabel(Words.back),
              ..._content(context, data.$1, data.$2, reload),
            ]),
          ),
        ),
      );

  /// Three kinds of market, each once: running (Stop is offered), stopped by the client (30 second undo, then the
  /// password) and halted by the loss limit (password only). A market that is both stopped and halted counts as halted.
  List<Widget> _content(BuildContext context, List<MarketHome> markets, Map<String, Safety> halted, Future<void> Function() reload) {
    final haltedMarkets = markets.where((m) => m.halted).toList();
    final stopped = markets.where((m) => m.stopped && !m.halted).toList();
    final running = markets.where((m) => !m.stopped && !m.halted).toList();
    final undoOpen = _undoUntil != null && SessionScope.of(context).now().isBefore(_undoUntil!);
    final needsPassword = stopped.isNotEmpty || haltedMarkets.isNotEmpty;
    return [
      if (haltedMarkets.isNotEmpty) ..._haltedView(haltedMarkets, halted),
      if (stopped.isNotEmpty) ..._stoppedView(stopped, undoOpen, reload),
      if (running.isNotEmpty) ..._ask(reload),
      if (needsPassword) ..._resumeForm([...stopped, ...haltedMarkets], reload),
    ];
  }

  /// The undo button must go away by itself when the 30 seconds pass, not only on the next load.
  void _watchUndo(DateTime until) {
    _undoTimer?.cancel();
    final wait = until.difference(SessionScope.of(context).now());
    if (wait <= Duration.zero) return;
    _undoTimer = Timer(wait, () {
      if (mounted) setState(() {});
    });
  }

  List<Widget> _ask(Future<void> Function() reload) => [
        const Padding(padding: EdgeInsets.fromLTRB(4, 4, 4, 14), child: Text(Words.askStopTitle, key: Key('stop-ask'), style: TextStyle(fontSize: 32, fontWeight: FontWeight.w800))),
        const _Point(Words.noNewOrders, Words.waitingOrdersCancelled),
        const _Point(Words.sharesStayYours, Words.botSellsNothing),
        if (_error != null && _errorFromStop) Padding(padding: const EdgeInsets.only(top: 8), child: Text(_error!, key: const Key('stop-error'), style: const TextStyle(fontSize: 17, color: Palette.danger))),
        const SizedBox(height: 16),
        FilledButton(
          key: const Key('stop-confirm'),
          style: FilledButton.styleFrom(backgroundColor: Palette.danger),
          onPressed: _busy
              ? null
              : () => _act((api) async {
                    final r = await api.stop('all');
                    if (r.undoUntil != null) {
                      _undoUntil = DateTime.tryParse(r.undoUntil!);
                      if (_undoUntil != null) _watchUndo(_undoUntil!);
                    }
                  }, reload, fromStop: true),
          child: Text(_busy ? '…' : Words.doStop),
        ),
      ];

  List<Widget> _stoppedView(List<MarketHome> stopped, bool undoOpen, Future<void> Function() reload) => [
        const Padding(padding: EdgeInsets.fromLTRB(4, 4, 4, 14), child: Text(Words.stoppedTitle, key: Key('stopped-title'), style: TextStyle(fontSize: 32, fontWeight: FontWeight.w800))),
        const _Point(Words.noNewOrders, Words.ordersCancelled),
        const _Point(Words.sharesStayYours, Words.botSellsNothing),
        const _Point(Words.needPasswordToResume, Words.phoneInOtherHands),
        if (undoOpen) ...[
          const Padding(padding: EdgeInsets.only(top: 6, bottom: 8), child: Text(Words.undoHelp, style: TextStyle(fontSize: 16, color: Palette.muted))),
          OutlinedButton(
            key: const Key('undo-stop'),
            onPressed: _busy
                ? null
                : () => _act((api) async {
                      for (final m in stopped) {
                        await api.resume(m.market);
                      }
                    }, reload),
            child: const Text(Words.undoStop),
          ),
        ],
      ];

  List<Widget> _haltedView(List<MarketHome> halted, Map<String, Safety> safety) => [
        const Padding(padding: EdgeInsets.fromLTRB(4, 4, 4, 14), child: Text(Words.haltedTitle, key: Key('halted-title'), style: TextStyle(fontSize: 28, fontWeight: FontWeight.w800, color: Palette.danger))),
        if (halted.any((m) => m.paper)) const PaperBanner(),
        for (final m in halted)
          Container(
            key: Key('halted-${m.market}'),
            margin: const EdgeInsets.only(bottom: 10),
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(Words.marketName(m.market), style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
              Text('${Words.nowValue} ${money(m.currency, m.value)}', style: const TextStyle(fontSize: 16)),
              if (safety[m.market]?.stopValue != null) Text('${money(m.currency, safety[m.market]!.stopValue!)} ${Words.stopsBelow}', style: const TextStyle(fontSize: 15, color: Palette.muted)),
              if (safety[m.market] != null) Text(Words.lossLimitRestarts(_pct(safety[m.market]!.totalLossLimitPct)), style: const TextStyle(fontSize: 15)),
            ]),
          ),
        const _Point(Words.sharesStayYours, Words.botSellsNothing),
      ];

  static String _pct(double v) => v == v.roundToDouble() ? v.toStringAsFixed(0) : v.toString();

  List<Widget> _resumeForm(List<MarketHome> markets, Future<void> Function() reload) => [
        const SizedBox(height: 16),
        const Text(Words.password, style: TextStyle(fontSize: 17, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        TextField(
          key: const Key('resume-password'),
          controller: _password,
          obscureText: true,
          autocorrect: false,
          enableSuggestions: false,
          style: const TextStyle(fontSize: 22),
          decoration: InputDecoration(filled: true, fillColor: Palette.white, border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none)),
        ),
        if (_error != null && !_errorFromStop) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, key: const Key('stop-error'), style: const TextStyle(fontSize: 17, color: Palette.danger))),
        const SizedBox(height: 16),
        FilledButton(
          key: const Key('resume-button'),
          onPressed: _busy
              ? null
              : () {
                  if (_password.text.isEmpty) {
                    setState(() {
                      _error = Words.enterPassword;
                      _errorFromStop = false;
                    });
                    return;
                  }
                  final password = _password.text;
                  _act((api) async {
                    // One market at a time. The first wrong password stops the rest.
                    for (final m in markets) {
                      await api.resume(m.market, password: password);
                    }
                  }, reload);
                },
          child: Text(_busy ? '…' : Words.resumeButton),
        ),
      ];
}

class _Point extends StatelessWidget {
  const _Point(this.title, this.body);

  final String title;
  final String body;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(4, 6, 4, 10),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: const TextStyle(fontSize: 21, fontWeight: FontWeight.w700)),
          Text(body, style: const TextStyle(fontSize: 16, color: Palette.muted)),
        ]),
      );
}
