import 'package:flutter/widgets.dart';

import 'api.dart';
import 'links.dart';
import 'models.dart';

/// What every screen needs: the API client, a clock, and the way to leave when the login has expired.
class Session {
  Session({required this.api, required this.now, required this.onExpired, this.linkOpener = openInBrowser});

  final ApiClient api;
  final DateTime Function() now;
  final LinkOpener linkOpener;

  /// Opens a link from the server in the browser. Returns false when it was refused or could not open.
  Future<bool> open(String? url) async {
    final uri = safeLink(url);
    if (uri == null) return false;
    try {
      return await linkOpener(uri);
    } catch (_) {
      return false;
    }
  }

  /// Goes up by one each time the app comes back to the front. Main listens and asks the server again.
  final ValueNotifier<int> resumes = ValueNotifier<int>(0);

  /// True while Logout waits for the server. Main shows a spinner and switches the button off.
  final ValueNotifier<bool> loggingOut = ValueNotifier<bool>(false);

  /// Called when the server says the login is no longer valid. The app goes back to the login screen.
  final VoidCallback onExpired;
}

/// Gives the Session to every screen below it.
class SessionScope extends InheritedWidget {
  const SessionScope({super.key, required this.session, required super.child});

  final Session session;

  static Session of(BuildContext context) => context.dependOnInheritedWidgetOfExactType<SessionScope>()!.session;

  @override
  bool updateShouldNotify(SessionScope old) => session != old.session;
}

/// What a screen shows when a call fails. LoginExpired is handled by the caller (it leaves the screen).
enum Problem { noConnection, notAllowed, notFound, wrongPassword, undoOver, tooManyAttempts, server }

Problem problemOf(Object error) {
  if (error is NoConnection) return Problem.noConnection;
  if (error is WrongPassword) return Problem.wrongPassword;
  if (error is UndoTimeOver) return Problem.undoOver;
  if (error is TooManyAttempts) return Problem.tooManyAttempts;
  if (error is ApiProblem) {
    if (error.code == 'not_allowed') return Problem.notAllowed;
    if (error.status == 404) return Problem.notFound;
  }
  return Problem.server;
}

/// Markets by name, so an order screen can tell whether its market is paper.
bool isPaper(List<MarketHome> markets, String market) => markets.any((m) => m.market == market && m.paper);
