import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../parts.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';
import 'capital_limit_screen.dart';

/// Limits and mode. The client reads it. The capital limit is the only number the app may change.
class SafetyScreen extends StatelessWidget {
  const SafetyScreen({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Column(children: [
            const TabHeader(Words.safetyTitle),
            Expanded(
              child: PerMarket<Safety>(
                load: (api, market) => api.safety(market),
                builder: (context, market, s, reload) => ScrollPage(children: [
                  if (market.paper) const PaperBanner(),
                  if (s.mode != 'live')
                    Padding(padding: const EdgeInsets.fromLTRB(4, 4, 4, 4), child: Text(Words.botCannotOrder, key: const Key('bot-cannot-order'), style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800))),
                  Padding(padding: const EdgeInsets.fromLTRB(4, 0, 4, 12), child: Text(Words.checksDone(s.checksOk, s.checks.length), style: const TextStyle(fontSize: 16, color: Palette.muted))),
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
                    child: Column(children: [
                      _Row(Words.modeIs, Words.modeLabel(s.mode), key: const Key('mode-now')),
                      if (s.requestedMode != s.mode) _Row(Words.modeAsked, Words.modeLabel(s.requestedMode), key: const Key('mode-asked')),
                      for (final c in s.checks)
                        _Row(Words.check(c.id), c.ok ? Words.checkOk : (c.id == 'paper_run' ? Words.paperDaysLine(s.paperDays, s.paperDaysRequired) : Words.checkNotYet), key: Key('check-${c.id}'), good: c.ok),
                    ]),
                  ),
                  const SizedBox(height: 14),
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Text(Words.lossLimit, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                      Text(Words.dailyLoss(_pct(s.dailyLossLimitPct)), style: const TextStyle(fontSize: 17)),
                      const Text(Words.dailyLossHelp, style: TextStyle(fontSize: 14, color: Palette.muted)),
                      Text(Words.totalLoss(_pct(s.totalLossLimitPct)), style: const TextStyle(fontSize: 17)),
                      if (s.stopValue != null) Text('${money(s.currency, s.stopValue!)} ${Words.stopsBelow}', key: const Key('stop-value'), style: const TextStyle(fontSize: 14, color: Palette.muted)),
                      const SizedBox(height: 6),
                      const Text(Words.cannotChangeLimit, style: TextStyle(fontSize: 14, color: Palette.muted)),
                    ]),
                  ),
                  const SizedBox(height: 14),
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Text(Words.capitalTitle, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                      const Text(Words.capitalHelp, style: TextStyle(fontSize: 14, color: Palette.muted)),
                      const SizedBox(height: 6),
                      Text(s.maxCapital == null ? Words.capitalNotSet : money(s.currency, s.maxCapital!), key: const Key('capital-now'), style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w800)),
                      Text('${Words.capitalUsed}: ${money(s.currency, s.capitalUsed)}', style: const TextStyle(fontSize: 15)),
                      const SizedBox(height: 10),
                      OutlinedButton(
                        key: const Key('change-capital'),
                        onPressed: () async {
                          await Navigator.of(context).push<bool>(MaterialPageRoute<bool>(builder: (_) => CapitalLimitScreen(safety: s, paper: market.paper)));
                          // Also when the reply was lost: the change may have been made, so ask the server again.
                          await reload();
                        },
                        child: const Text(Words.changeCapital),
                      ),
                    ]),
                  ),
                ]),
              ),
            ),
          ]),
        ),
      );

  static String _pct(double v) => v == v.roundToDouble() ? v.toStringAsFixed(0) : v.toString();
}

class _Row extends StatelessWidget {
  const _Row(this.label, this.value, {super.key, this.good});

  final String label;
  final String value;
  final bool? good;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 6),
        child: Row(children: [
          Expanded(child: Text(label, style: const TextStyle(fontSize: 17))),
          Text(value, style: TextStyle(fontSize: 16, fontWeight: FontWeight.w700, color: good == null ? Palette.ink : (good! ? Palette.good : Palette.muted))),
        ]),
      );
}
