// Notifications (P6). A fake stands in for Firebase, so nothing leaves the computer. All data is invented.
import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:tradebot_app/src/push.dart';
import 'package:tradebot_app/src/strings.dart';

import 'fake_server.dart';
import 'screens_test.dart' show idA, key, start, tap;

class FakePush implements Push {
  FakePush({this.allow = true, this.initial});
  final bool allow;
  final PushTap? initial;
  int asked = 0, registered = 0, unregistered = 0;
  final idsCtl = StreamController<String>.broadcast();
  final tapsCtl = StreamController<PushTap>.broadcast();

  @override
  Future<bool> askPermission() async {
    asked++;
    return allow;
  }

  @override
  Future<void> register() async {
    registered++;
    idsCtl.add('installation-1');
  }

  @override
  Stream<String> get ids => idsCtl.stream;
  @override
  Stream<PushTap> get taps => tapsCtl.stream;
  @override
  Future<PushTap?> initialTap() async => initial;
  @override
  Future<void> unregister() async => unregistered++;
}

List<Map<String, dynamic>> devices(FakeServer s) => [for (final c in s.calls('POST', '/v1/devices')) c.json];

void main() {
  testWidgets('a logged-in app asks permission, registers and tells the server', (t) async {
    final p = FakePush();
    final s = await start(t, push: p);
    expect((p.asked, p.registered), (1, 1));
    expect(devices(s.server), [{'installation_id': 'installation-1', 'platform': 'android'}]);
  });

  testWidgets('a refused permission sends nothing and the app still works', (t) async {
    final p = FakePush(allow: false);
    final s = await start(t, push: p);
    expect(p.registered, 0);
    expect(devices(s.server), isEmpty);
    expect(find.text(Words.mainTitle(2)), findsOneWidget);
  });

  testWidgets('a new id is sent again', (t) async {
    final p = FakePush();
    final s = await start(t, push: p);
    p.idsCtl.add('installation-2');
    await t.pumpAndSettle();
    expect(devices(s.server).last['installation_id'], 'installation-2');
  });

  testWidgets('a tap on a notification opens its order', (t) async {
    final p = FakePush();
    await start(t, push: p);
    p.tapsCtl.add(const PushTap(idA));
    await t.pumpAndSettle();
    expect(find.text(Words.orderTitle), findsOneWidget);
    expect(find.text('DEMOA'), findsOneWidget);
  });

  testWidgets('an app opened from a notification shows the order', (t) async {
    await start(t, push: FakePush(initial: const PushTap(idA)));
    expect(find.text(Words.orderTitle), findsOneWidget);
  });

  testWidgets('a tap without an order shows Main', (t) async {
    final p = FakePush();
    await start(t, push: p);
    await tap(t, key('order-$idA'));
    p.tapsCtl.add(const PushTap(null));
    await t.pumpAndSettle();
    expect(find.text(Words.orderTitle), findsNothing);
    expect(find.text(Words.mainTitle(2)), findsOneWidget);
  });

  testWidgets('a tap while logged out is kept and opens after login', (t) async {
    final p = FakePush(initial: const PushTap(idA));
    await start(t, token: null, push: p);
    expect(p.asked, 0);
    expect(find.text(Words.orderTitle), findsNothing);
    await t.enterText(key('username'), goodUser);
    await t.enterText(key('password'), goodPassword);
    await tap(t, key('login-button'));
    expect(find.text(Words.orderTitle), findsOneWidget);
    expect(p.asked, 1);
  });

  testWidgets('logout unregisters the phone, an expired login does not', (t) async {
    final p = FakePush();
    final s = await start(t, push: p);
    s.server.tokenValid = false;
    await tap(t, key('refresh'));
    expect(find.text(Words.sessionExpired), findsOneWidget);
    expect(p.unregistered, 0);
    s.server.tokenValid = true;
    await t.enterText(key('username'), goodUser);
    await t.enterText(key('password'), goodPassword);
    await tap(t, key('login-button'));
    await tap(t, key('logout'));
    expect(p.unregistered, 1);
  });
}
