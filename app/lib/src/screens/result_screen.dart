import 'package:material_ui/material_ui.dart';

import '../format.dart';
import '../models.dart';
import '../parts.dart';
import '../strings.dart';
import '../theme.dart';
import '../widgets.dart';

/// How the bot did, with the two curves the server gives: with news and without news.
class ResultScreen extends StatelessWidget {
  const ResultScreen({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Column(children: [
            const TabHeader(Words.resultTitle),
            Expanded(
              child: PerMarket<Results>(
                load: (api, market) => api.results(market),
                builder: (context, market, r, _) {
                  final up = r.changePct >= 0;
                  return ScrollPage(children: [
                    if (market.paper) const PaperBanner(),
                    RunInfo(markets: [market]),
                    Container(
                      key: const Key('strategy-verdict'),
                      padding: const EdgeInsets.all(16),
                      decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
                      child: Text(r.backtestPassed ? Words.strategyPassed : Words.strategyFailed, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: r.backtestPassed ? Palette.good : Palette.danger)),
                    ),
                    const SizedBox(height: 14),
                    Container(
                      padding: const EdgeInsets.all(16),
                      decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
                      child: Column(children: [
                        _Fact(Words.startValue, money(r.currency, r.startValue)),
                        _Fact(Words.nowValue, money(r.currency, r.value)),
                        _Fact(Words.changeLabel, '${up ? '+' : ''}${r.changePct.toStringAsFixed(2)}%', color: up ? Palette.good : Palette.danger),
                        _Fact(Words.tradesLabel, '${r.trades}'),
                        _Fact(Words.winsLabel, '${r.wins}'),
                        _Fact(Words.biggestFall, '${r.maxDrawdownPct.toStringAsFixed(1)}%'),
                        _Fact(Words.paperDaysLine(r.paperDays, r.paperDaysRequired), ''),
                      ]),
                    ),
                    const SizedBox(height: 14),
                    Container(
                      padding: const EdgeInsets.all(16),
                      decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(16)),
                      child: r.curve.length < 2
                          ? const Text(Words.noCurve, key: Key('no-curve'))
                          : Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                              SizedBox(height: 160, child: CustomPaint(key: const Key('curve'), size: Size.infinite, painter: _CurvePainter(r.curve), child: const SizedBox.expand())),
                              const SizedBox(height: 8),
                              const Row(children: [
                                _Legend(Palette.ink, Words.withNews),
                                SizedBox(width: 16),
                                _Legend(Palette.muted, Words.withoutNews),
                              ]),
                            ]),
                    ),
                  ]);
                },
              ),
            ),
          ]),
        ),
      );
}

class _Fact extends StatelessWidget {
  const _Fact(this.label, this.value, {this.color});

  final String label;
  final String value;
  final Color? color;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.symmetric(vertical: 5),
        child: Row(children: [
          Expanded(child: Text(label, style: const TextStyle(fontSize: 16, color: Palette.muted))),
          Text(value, style: TextStyle(fontSize: 18, fontWeight: FontWeight.w700, color: color)),
        ]),
      );
}

class _Legend extends StatelessWidget {
  const _Legend(this.color, this.label);

  final Color color;
  final String label;

  @override
  Widget build(BuildContext context) => Row(children: [
        Container(width: 16, height: 4, color: color),
        const SizedBox(width: 6),
        Text(label, style: const TextStyle(fontSize: 14)),
      ]);
}

/// Two lines on one scale. The values come from the server. This only draws them.
class _CurvePainter extends CustomPainter {
  _CurvePainter(this.points);

  final List<CurvePoint> points;

  @override
  void paint(Canvas canvas, Size size) {
    final all = [for (final p in points) ...[p.withNews, p.withoutNews]];
    final low = all.reduce((a, b) => a < b ? a : b);
    final high = all.reduce((a, b) => a > b ? a : b);
    final span = (high - low) == 0 ? 1.0 : (high - low);
    Offset at(int i, double v) => Offset(size.width * i / (points.length - 1), size.height - size.height * (v - low) / span);
    void line(double Function(CurvePoint) value, Color color, double width) {
      final path = Path()..moveTo(at(0, value(points.first)).dx, at(0, value(points.first)).dy);
      for (var i = 1; i < points.length; i++) {
        final o = at(i, value(points[i]));
        path.lineTo(o.dx, o.dy);
      }
      canvas.drawPath(path, Paint()..color = color..style = PaintingStyle.stroke..strokeWidth = width..strokeJoin = StrokeJoin.round);
    }

    line((p) => p.withoutNews, Palette.muted, 2);
    line((p) => p.withNews, Palette.ink, 3);
  }

  @override
  bool shouldRepaint(_CurvePainter old) => old.points != points;
}
