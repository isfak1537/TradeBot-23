// Notifications (P6). The app talks to this interface only, so the tests can stand in for Firebase. The real version is
// in firebase_push.dart. A build without the Firebase config file uses NoPush and has no notifications.

/// What a tap on a notification asks for. No order id means: just open Main.
class PushTap {
  const PushTap(this.orderId);

  /// The server puts the order in the notification's data as `order_id`.
  factory PushTap.fromData(Map<String, dynamic> data) {
    final id = data['order_id'];
    return PushTap(id is String && id.isNotEmpty ? id : null);
  }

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

  /// The title of a notification that arrives while the app is open. Android shows nothing for it by itself.
  Stream<String> get arrived;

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
  Stream<String> get arrived => const Stream.empty();
  @override
  Future<PushTap?> initialTap() async => null;
  @override
  Future<void> unregister() async {}
}
