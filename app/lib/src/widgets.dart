import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'session.dart';
import 'strings.dart';
import 'theme.dart';

/// Said on every order and amount screen while the market uses fake money.
class PaperBanner extends StatelessWidget {
  const PaperBanner({super.key});

  @override
  Widget build(BuildContext context) => Container(
        key: const Key('paper-banner'),
        width: double.infinity,
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
        decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(14), border: Border.all(color: Palette.orderCard, width: 2)),
        child: const Row(children: [
          Icon(Icons.info_outline, color: Palette.ink),
          SizedBox(width: 10),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(Words.paperBanner, style: TextStyle(fontWeight: FontWeight.w700, fontSize: 17)),
              Text(Words.paperHelp),
            ]),
          ),
        ]),
      );
}

/// A problem message with a way to try again. Never shows old data.
class ProblemBox extends StatelessWidget {
  const ProblemBox({super.key, required this.problem, this.onRetry});

  final Problem problem;
  final VoidCallback? onRetry;

  static String text(Problem p) => switch (p) {
        Problem.noConnection => Words.noConnection,
        Problem.notAllowed => Words.notAllowed,
        Problem.notFound => Words.orderNotFound,
        Problem.wrongPassword => Words.wrongPassword,
        Problem.undoOver => Words.undoTooLate,
        Problem.tooManyAttempts => Words.tooManyAttempts,
        Problem.server => Words.serverProblem,
      };

  @override
  Widget build(BuildContext context) => Column(mainAxisSize: MainAxisSize.min, children: [
        Text(text(problem), key: const Key('problem'), textAlign: TextAlign.center, style: const TextStyle(fontSize: 17, color: Palette.danger)),
        if (onRetry != null) ...[
          const SizedBox(height: 12),
          OutlinedButton(key: const Key('retry'), onPressed: onRetry, child: const Text(Words.retry)),
        ],
      ]);
}

/// The little back arrow with a label, like the design.
class BackLabel extends StatelessWidget {
  const BackLabel(this.label, {super.key});

  final String label;

  @override
  Widget build(BuildContext context) => Align(
        alignment: Alignment.centerLeft,
        child: TextButton.icon(
          onPressed: () => Navigator.of(context).maybePop(),
          icon: const Icon(Icons.chevron_left, color: Palette.ink),
          label: Text(label, style: const TextStyle(fontSize: 17, fontWeight: FontWeight.w600, color: Palette.ink)),
        ),
      );
}

/// Runs a call and handles the one failure every screen treats the same way.
/// Returns null when the login expired (the app is already going back to the login screen).
Future<T?> guard<T>(BuildContext context, Future<T> Function() call, void Function(Problem) onProblem) async {
  final session = SessionScope.of(context);
  try {
    return await call();
  } on LoginExpired {
    session.onExpired();
    return null;
  } on ApiException catch (e) {
    onProblem(problemOf(e));
    return null;
  }
}

/// Said on a buy order whose news was not checked (PRD R20).
class NewsNotCheckedNote extends StatelessWidget {
  const NewsNotCheckedNote({super.key});

  @override
  Widget build(BuildContext context) => Container(
        key: const Key('news-not-checked'),
        width: double.infinity,
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(color: Palette.white, borderRadius: BorderRadius.circular(14), border: Border.all(color: Palette.danger, width: 2)),
        child: const Text(Words.newsNotChecked, style: TextStyle(fontSize: 17, fontWeight: FontWeight.w600, color: Palette.danger)),
      );
}
