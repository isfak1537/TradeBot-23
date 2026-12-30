// The real notifications, through Firebase Cloud Messaging (P6). Kept thin: what the app does with them is in app.dart
// and tested there with a stand-in.
import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';

import 'push.dart';

/// Firebase if it can start, else NoPush: a build without google-services.json must still open.
Future<Push> startPush() async {
  try {
    await Firebase.initializeApp();
    return FirebasePush();
  } catch (_) {
    return const NoPush();
  }
}

class FirebasePush implements Push {
  FirebaseMessaging get _messaging => FirebaseMessaging.instance;

  @override
  Future<bool> askPermission() async {
    final status = (await _messaging.requestPermission()).authorizationStatus;
    return status == AuthorizationStatus.authorized || status == AuthorizationStatus.provisional;
  }

  @override
  Future<void> register() => _messaging.register();

  @override
  Stream<String> get ids => _messaging.onRegistered;

  @override
  Stream<PushTap> get taps => FirebaseMessaging.onMessageOpenedApp.map((m) => PushTap.fromData(m.data));

  @override
  Stream<String> get arrived =>
      FirebaseMessaging.onMessage.map((m) => m.notification?.title ?? '').where((title) => title.isNotEmpty);

  @override
  Future<PushTap?> initialTap() async {
    final message = await _messaging.getInitialMessage();
    return message == null ? null : PushTap.fromData(message.data);
  }

  @override
  Future<void> unregister() => _messaging.unregister();
}
