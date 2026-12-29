import 'package:flutter/widgets.dart';

import 'api.dart';
import 'models.dart';

/// What every screen needs: the API client, a clock, and the way to leave when the login has expired.
class Session {
  Session({required this.api, required this.now, required this.onExpired});

  final ApiClient api;
  final DateTime Function() now;

  /// Goes up by one each time the app comes back to the front. Main listens and asks the server again.
  final ValueNotifier<int> resumes = ValueNotifier<int>(0);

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
enum Problem { noConnection, notAllowed, notFound, server }

Problem problemOf(Object error) {
  if (error is NoConnection) return Problem.noConnection;
  if (error is ApiProblem) {
    if (error.code == 'not_allowed') return Problem.notAllowed;
    if (error.status == 404) return Problem.notFound;
  }
  return Problem.server;
}

/// Markets by name, so an order screen can tell whether its market is paper.
bool isPaper(List<MarketHome> markets, String market) => markets.any((m) => m.market == market && m.paper);
