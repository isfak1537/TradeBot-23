// Notifications (P6). The app talks to this interface only, so the tests can stand in for Firebase. The real Firebase
// version comes when the Firebase project exists; until then the app uses NoPush and behaves as before.

/// What a tap on a notification asks for. No order id means: just open Main.
class PushTap {
  const PushTap(this.orderId);
  final String? orderId;
}

abstract class Push {
  /// Asks the client to allow notifications. False: the app sends nothing to the server and works as before.
  Future<bool> askPermission();

  /// Asks Firebase to register this phone. The installation id then arrives on [ids].
  Future<void> register();

  /// The installation id, at registration and again whenever it changes.
  Stream<String> get ids;

  /// A tap on a notification while the app is running.
  Stream<PushTap> get taps;

  /// The tap that started a closed app, or null.
  Future<PushTap?> initialTap();

  /// Stops notifications to this phone (on logout).
  Future<void> unregister();
}

class NoPush implements Push {
  const NoPush();

  @override
  Future<bool> askPermission() async => false;
  @override
  Future<void> register() async {}
  @override
  Stream<String> get ids => const Stream.empty();
  @override
  Stream<PushTap> get taps => const Stream.empty();
  @override
  Future<PushTap?> initialTap() async => null;
  @override
  Future<void> unregister() async {}
}
