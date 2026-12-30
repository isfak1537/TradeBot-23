// Notifications (P6). A fake stands in for Firebase, so nothing leaves the computer. All data is invented.
import 'dart:async';

import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tradebot_app/src/app.dart';
import 'package:tradebot_app/src/push.dart';
import 'package:tradebot_app/src/strings.dart';

import 'fake_server.dart';
import 'screens_test.dart' show S, idA, key, start, tap;

class FakePush implements Push {
  FakePush({this.allow = true, this.initial});
  final bool allow;
  final PushTap? initial;
  int asked = 0, registered = 0, unregistered = 0;
  bool offline = false; // unregister fails
  final idsCtl = StreamController<String>.broadcast();
  final tapsCtl = StreamController<PushTap>.broadcast();
  final arrivedCtl = StreamController<String>.broadcast();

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
  Stream<String> get arrived => arrivedCtl.stream;
  @override
  Future<PushTap?> initialTap() async => initial;
  @override
  Future<void> unregister() async {
    unregistered++;
    if (offline) throw Exception('no connection');
  }
}

/// Closes the app and opens it again: the same server and the same phone storage.
Future<void> open(WidgetTester t, S s, Push push) async {
  await t.pumpWidget(const SizedBox());
  await t.pumpWidget(TradeBotApp(api: s.api, now: () => DateTime(2026, 12, 28, 9), linkOpener: (_) async => true, push: push));
  await t.pumpAndSettle();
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

  testWidgets('a notification while the app is open shows its title and asks the server again', (t) async {
    final p = FakePush();
    final s = await start(t, push: p);
    final before = s.server.calls('GET', '/v1/home').length;
    p.arrivedCtl.add('DSE: new order');
    await t.pumpAndSettle();
    expect(find.text('DSE: new order'), findsOneWidget);
    expect(s.server.calls('GET', '/v1/home').length, greaterThan(before));
  });

  testWidgets('a notification at the login screen does nothing', (t) async {
    final p = FakePush();
    final s = await start(t, token: null, push: p);
    p.arrivedCtl.add('DSE: new order');
    await t.pumpAndSettle();
    expect(find.text('DSE: new order'), findsNothing);
    expect(s.server.calls('GET', '/v1/home'), isEmpty);
  });

  group('logout takes this phone off the server', () {
    const offlineText = 'Internet নেই, তাই এই phone-এ notification আরও কিছুক্ষণ আসতে পারে। Internet চালু করে app একবার খুলুন।';

    const stillOnText = 'এই phone-এ notification এখনো আসতে পারে। আবার login করে একবার Logout চাপুন।';

    Future<S> loggedIn(WidgetTester t) async {
      final f = setup(token: goodToken);
      final s = S(f.server, f.tokens, f.api);
      await s.tokens.setLoginExpiry('2026-12-28T23:00:00+06:00');
      await open(t, s, FakePush());
      return s;
    }

    Future<S> loggedOutOffline(WidgetTester t) async {
      final s = await loggedIn(t);
      s.server.offline = true;
      await tap(t, key('logout'));
      s.server.offline = false;
      s.server.seen.clear();
      return s;
    }

    List<Seen> logouts(S s) => s.server.calls('POST', '/v1/logout').toList();

    testWidgets('logout sends the installation id', (t) async {
      final s = await loggedIn(t);
      await tap(t, key('logout'));
      expect(logouts(s).single.json, {'installation_id': 'installation-1'});
      expect(await s.tokens.pendingLogout(), isNull);
      expect(find.text(offlineText), findsNothing);
    });

    testWidgets('without internet the app says at once that notifications may still come', (t) async {
      final s = await loggedOutOffline(t);
      expect(find.text(offlineText), findsOneWidget);
      expect(await s.tokens.read(), isNull);
      expect((await s.tokens.pendingLogout())!.installationId, 'installation-1');
    });

    testWidgets('a server error keeps the old message, and is tried again too', (t) async {
      final s = await loggedIn(t);
      s.server.failLogoutWith = 500;
      await tap(t, key('logout'));
      expect(find.text(Words.loggedOutNotTold), findsOneWidget);
      expect(await s.tokens.pendingLogout(), isNotNull);
    });

    testWidgets('the next start sends it again with the old token, without a login, and only that', (t) async {
      final s = await loggedOutOffline(t);
      await open(t, s, FakePush());
      final sent = logouts(s).single;
      expect(sent.json, {'installation_id': 'installation-1'});
      expect(sent.headers['authorization'], 'Bearer $goodToken');
      expect(s.server.seen.length, 1); // the old token opens no page
      expect(await s.tokens.pendingLogout(), isNull);
      expect(find.text(Words.loginButton), findsOneWidget);
      await open(t, s, FakePush());
      expect(logouts(s).length, 1);
    });

    testWidgets('it is also sent when the client comes back to the app, and kept while still offline', (t) async {
      final s = await loggedOutOffline(t);
      s.server.offline = true;
      await open(t, s, FakePush());
      expect(await s.tokens.pendingLogout(), isNotNull);
      s.server.offline = false;
      s.server.seen.clear();
      for (final state in [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused,
          AppLifecycleState.hidden, AppLifecycleState.inactive, AppLifecycleState.resumed]) {
        t.binding.handleAppLifecycleStateChanged(state);
      }
      await t.pumpAndSettle();
      expect(logouts(s).length, 1);
      expect(await s.tokens.pendingLogout(), isNull);
    });

    testWidgets('an expired token is deleted and not sent', (t) async {
      final s = await loggedOutOffline(t);
      await t.pumpWidget(const SizedBox());
      await t.pumpWidget(TradeBotApp(api: s.api, now: () => DateTime.utc(2026, 12, 30), linkOpener: (_) async => true, push: FakePush()));
      await t.pumpAndSettle();
      expect(logouts(s), isEmpty);
      expect(await s.tokens.pendingLogout(), isNull);
      expect(find.text(stillOnText), findsOneWidget);
    });

    testWidgets('logout with an expired token says that notifications may still come', (t) async {
      final s = await loggedIn(t);
      s.server.tokenValid = false; // the server answers 401 and removes no phone
      await tap(t, key('logout'));
      expect(find.text(stillOnText), findsOneWidget);
      expect(await s.tokens.read(), isNull);
      expect(await s.tokens.pendingLogout(), isNull);
    });

    testWidgets('a token the server already refuses is deleted', (t) async {
      final s = await loggedOutOffline(t);
      s.server.tokenValid = false;
      await open(t, s, FakePush());
      expect(await s.tokens.pendingLogout(), isNull);
      expect(find.text(stillOnText), findsOneWidget);
    });

    testWidgets('after a new login the old token is cancelled without the id, so this phone stays on', (t) async {
      final s = await loggedOutOffline(t);
      s.server.offline = true;
      await open(t, s, FakePush());
      s.server.offline = false;
      s.server.failLogoutWith = 500; // still not told at the login screen
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), goodPassword);
      await tap(t, key('login-button'));
      s.server.failLogoutWith = null;
      s.server.seen.clear();
      await open(t, s, FakePush());
      expect(logouts(s).single.json, isEmpty);
      expect(find.text(stillOnText), findsNothing); // logged in: the next logout removes this phone
      expect(devices(s.server), [{'installation_id': 'installation-1', 'platform': 'android'}]);
    });
  });

  group('logout while Firebase cannot be reached', () {
    Future<(S, FakePush)> loggedOutOffline(WidgetTester t) async {
      final f = setup(token: goodToken);
      final s = S(f.server, f.tokens, f.api);
      final p = FakePush()..offline = true;
      await open(t, s, p);
      await tap(t, key('logout'));
      expect(p.unregistered, 1);
      return (s, p);
    }

    testWidgets('it is tried again at the next start, until it works', (t) async {
      final (s, _) = await loggedOutOffline(t);
      final stillOffline = FakePush()..offline = true;
      await open(t, s, stillOffline);
      final online = FakePush();
      await open(t, s, online);
      final later = FakePush();
      await open(t, s, later);
      expect((stillOffline.unregistered, online.unregistered, later.unregistered), (1, 1, 0));
    });

    testWidgets('it is tried again when the client comes back to the app', (t) async {
      final (_, p) = await loggedOutOffline(t);
      p.offline = false;
      for (final state in [AppLifecycleState.inactive, AppLifecycleState.hidden, AppLifecycleState.paused,
          AppLifecycleState.hidden, AppLifecycleState.inactive, AppLifecycleState.resumed]) {
        t.binding.handleAppLifecycleStateChanged(state);
      }
      await t.pumpAndSettle();
      expect(p.unregistered, 2);
    });

    testWidgets('a new login cancels it: this phone should get notifications again', (t) async {
      final (s, _) = await loggedOutOffline(t);
      await open(t, s, FakePush()..offline = true);
      s.server.revoked = false; // the real server gives a new token; this stand-in has only one
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), goodPassword);
      await tap(t, key('login-button'));
      final next = FakePush();
      await open(t, s, next);
      expect((next.unregistered, next.registered), (0, 1));
    });

    testWidgets('a phone that never logged out is not unregistered at the login screen', (t) async {
      final p = FakePush();
      await start(t, token: null, push: p);
      expect(p.unregistered, 0);
    });
  });

  test('the data of a notification says which order to open', () {
    expect(PushTap.fromData({'order_id': idA}).orderId, idA);
    expect(PushTap.fromData({}).orderId, isNull);
    expect(PushTap.fromData({'order_id': ''}).orderId, isNull);
    expect(PushTap.fromData({'order_id': 7}).orderId, isNull);
  });
}
