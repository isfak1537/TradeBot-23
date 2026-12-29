import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tradebot_app/src/app.dart';
import 'package:tradebot_app/src/strings.dart';

import 'fake_server.dart';

const idA = 'dse-2026-12-29-DEMOA-BUY';
const idLow = 'dse-2026-12-29-DEMOB-BUY';
const idSell = 'dse-2026-12-29-DEMOC-SELL';
const idBlock = 'dse-2026-12-29-DEMOD-BUY';
const idBot = 'us-2026-12-29-DEMOL-BUY';

Future<S> start(WidgetTester t, {String? token = goodToken, void Function(FakeServer)? tweak}) async {
  t.view.physicalSize = const Size(390, 844);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
  final s = setup(token: token);
  tweak?.call(s.server);
  await t.pumpWidget(TradeBotApp(api: s.api, now: () => DateTime(2026, 12, 28, 9)));
  await t.pumpAndSettle();
  return S(s.server, s.tokens);
}

class S {
  S(this.server, this.tokens);
  final FakeServer server;
  final dynamic tokens;
}

Finder key(String k) => find.byKey(Key(k));

Future<void> tap(WidgetTester t, Finder f) async {
  await t.ensureVisible(f);
  await t.tap(f);
  await t.pumpAndSettle();
}

Future<void> openOrder(WidgetTester t, String id) => tap(t, key('order-$id'));

void main() {
  group('login', () {
    testWidgets('no token: the login screen opens and nothing is sent', (t) async {
      final s = await start(t, token: null);
      expect(find.text(Words.loginButton), findsOneWidget);
      expect(key('username'), findsOneWidget);
      expect(s.server.seen, isEmpty);
    });

    testWidgets('the password field hides what is typed', (t) async {
      await start(t, token: null);
      expect(t.widget<TextField>(key('password')).obscureText, isTrue);
      expect(t.widget<TextField>(key('password')).enableSuggestions, isFalse);
      expect(t.widget<TextField>(key('password')).autocorrect, isFalse);
    });

    testWidgets('a right login opens Main and keeps only the token', (t) async {
      final s = await start(t, token: null);
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), goodPassword);
      await tap(t, key('login-button'));
      expect(find.text(Words.mainTitle(2)), findsOneWidget);
      expect(await s.tokens.read(), goodToken);
    });

    testWidgets('a wrong password shows a message, stays on login and clears the password', (t) async {
      final s = await start(t, token: null);
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), 'wrong-password-123');
      await tap(t, key('login-button'));
      expect(find.text(Words.wrongLogin), findsOneWidget);
      expect(key('login-button'), findsOneWidget);
      expect(t.widget<TextField>(key('password')).controller!.text, isEmpty);
      expect(await s.tokens.read(), isNull);
    });

    testWidgets('too many attempts shows its own message', (t) async {
      await start(t, token: null, tweak: (s) => s.tooMany = true);
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), goodPassword);
      await tap(t, key('login-button'));
      expect(find.text(Words.tooManyAttempts), findsOneWidget);
    });

    testWidgets('no connection says so', (t) async {
      await start(t, token: null, tweak: (s) => s.offline = true);
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), goodPassword);
      await tap(t, key('login-button'));
      expect(find.text(Words.noConnection), findsOneWidget);
    });

    testWidgets('empty fields send nothing', (t) async {
      final s = await start(t, token: null);
      await tap(t, key('login-button'));
      expect(s.server.seen, isEmpty);
      expect(find.text(Words.fillBoth), findsOneWidget);
    });

    testWidgets('a double tap on the login button sends one request', (t) async {
      final s = await start(t, token: null);
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), goodPassword);
      await t.tap(key('login-button'));
      await t.tap(key('login-button'), warnIfMissed: false);
      await t.pumpAndSettle();
      expect(s.server.calls('POST', '/v1/login').length, 1);
    });
  });

  group('start and logout', () {
    testWidgets('a stored token opens Main without a login call', (t) async {
      final s = await start(t);
      expect(find.text(Words.mainTitle(2)), findsOneWidget);
      expect(s.server.calls('POST', '/v1/login'), isEmpty);
    });

    testWidgets('an expired login goes back to the login screen, says why and removes the token', (t) async {
      final s = await start(t, tweak: (s) => s.tokenValid = false);
      expect(find.text(Words.loginButton), findsOneWidget);
      expect(find.text(Words.sessionExpired), findsOneWidget);
      expect(await s.tokens.read(), isNull);
    });

    testWidgets('logout tells the server, removes the token and shows the login screen without a warning', (t) async {
      final s = await start(t);
      await tap(t, key('logout'));
      expect(find.text(Words.loginButton), findsOneWidget);
      expect(await s.tokens.read(), isNull);
      expect(find.text('DEMOA'), findsNothing);
      expect(s.server.calls('POST', '/v1/logout').length, 1);
      expect(find.text(Words.loggedOutNotTold), findsNothing);
    });

    testWidgets('logout with no connection still leaves, and says the server was not told', (t) async {
      final s = await start(t);
      s.server.offline = true;
      await tap(t, key('logout'));
      expect(find.text(Words.loginButton), findsOneWidget);
      expect(await s.tokens.read(), isNull);
      expect(find.text(Words.loggedOutNotTold), findsOneWidget);
    });

    testWidgets('a double tap on logout sends one request', (t) async {
      final s = await start(t, tweak: (s) => s.slowLogout = const Duration(milliseconds: 200));
      await t.tap(key('logout'));
      await t.tap(key('logout'), warnIfMissed: false);
      await t.pumpAndSettle(const Duration(seconds: 1));
      expect(s.server.calls('POST', '/v1/logout').length, 1);
    });

    testWidgets('after logout the old token is no longer good, and a new login works', (t) async {
      final s = await start(t);
      await tap(t, key('logout'));
      expect(s.server.revoked, isTrue);
      s.server.revoked = false; // a new login gives a new token on the real server
      await t.enterText(key('username'), goodUser);
      await t.enterText(key('password'), goodPassword);
      await tap(t, key('login-button'));
      expect(find.text(Words.mainTitle(2)), findsOneWidget);
    });
  });

  group('main', () {
    testWidgets('the title counts the orders the client can answer, and the date is shown', (t) async {
      await start(t);
      expect(find.text(Words.mainTitle(2)), findsOneWidget);
      expect(find.text(Words.dateLine(DateTime(2026, 12, 28))), findsOneWidget);
      expect(find.text('সোমবার, 28 ডিসেম্বর'), findsOneWidget);
    });

    testWidgets('a buy and a sell are shown with their side, symbol and shares', (t) async {
      await start(t);
      expect(find.descendant(of: key('order-$idA'), matching: find.text('DEMOA')), findsOneWidget);
      expect(find.descendant(of: key('order-$idA'), matching: find.text(Words.buy)), findsOneWidget);
      expect(find.descendant(of: key('order-$idSell'), matching: find.text(Words.sell)), findsOneWidget);
      expect(find.descendant(of: key('order-$idA'), matching: find.textContaining('30')), findsWidgets);
    });

    testWidgets('a low balance order is shown apart, with the label, the cost of one share and the amount available', (t) async {
      await start(t);
      expect(key('order-$idLow'), findsNothing); // not among the normal orders
      final card = key('low-balance-$idLow');
      expect(card, findsOneWidget);
      expect(find.descendant(of: card, matching: find.text('Low balance')), findsOneWidget);
      expect(find.descendant(of: card, matching: find.textContaining('540.15')), findsOneWidget);
      expect(find.descendant(of: card, matching: find.textContaining('200')), findsOneWidget);
      expect(find.text(Words.mainTitle(2)), findsOneWidget); // it is not counted
    });

    testWidgets('a blocked order is listed for information and cannot be opened to confirm', (t) async {
      await start(t);
      expect(key('blocked-$idBlock'), findsOneWidget);
      expect(key('order-$idBlock'), findsNothing);
    });

    testWidgets('an order the bot sends itself is not shown to answer', (t) async {
      await start(t);
      expect(find.text('DEMOL'), findsNothing);
    });

    testWidgets('while a market is paper the screen says fake money', (t) async {
      await start(t);
      expect(find.text('নকল টাকা'), findsWidgets);
      expect(key('paper-banner'), findsOneWidget);
    });

    testWidgets('no banner when no market is paper', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', mode: 'alert', waiting: 2), market('us', mode: 'off')]);
      expect(key('paper-banner'), findsNothing);
      expect(find.text('নকল টাকা'), findsNothing);
    });

    testWidgets('it shows when the bot last ran, in Dhaka time', (t) async {
      await start(t);
      expect(find.descendant(of: key('last-run'), matching: find.textContaining('15:02')), findsOneWidget);
      expect(key('last-run-failed'), findsNothing);
    });

    testWidgets('a failed bot run is shown clearly with its message', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', ok: false, waiting: 2), market('us')]);
      expect(key('last-run-failed'), findsOneWidget);
      expect(find.textContaining('Data check failed'), findsOneWidget);
    });

    testWidgets('no orders says so', (t) async {
      await start(t, tweak: (s) => s.orders = []);
      expect(find.text(Words.noOrders), findsOneWidget);
    });

    testWidgets('no connection says so and shows no order', (t) async {
      await start(t, tweak: (s) {
        s.offline = true;
        s.throwSocket = true;
      });
      expect(find.text(Words.noConnection), findsOneWidget);
      expect(find.text('DEMOA'), findsNothing);
      expect(find.text(Words.mainTitle(2)), findsNothing);
    });

    testWidgets('retry brings the orders back when the connection is back', (t) async {
      final s = await start(t, tweak: (s) => s.offline = true);
      s.server.offline = false;
      await tap(t, key('retry'));
      expect(find.text('DEMOA'), findsOneWidget);
      expect(find.text(Words.noConnection), findsNothing);
    });

    testWidgets('old data never stays on screen after a failed refresh', (t) async {
      final s = await start(t);
      expect(find.text('DEMOA'), findsOneWidget);
      s.server.offline = true;
      await tap(t, key('refresh'));
      expect(find.text('DEMOA'), findsNothing);
      expect(find.text(Words.noConnection), findsOneWidget);
    });

    testWidgets('a login that expires while the app is open goes to the login screen', (t) async {
      final s = await start(t);
      s.server.tokenValid = false;
      await tap(t, key('refresh'));
      expect(find.text(Words.loginButton), findsOneWidget);
      expect(find.text(Words.sessionExpired), findsOneWidget);
      expect(await s.tokens.read(), isNull);
    });

    testWidgets('Main asks for waiting orders only and never sends anything else', (t) async {
      final s = await start(t);
      expect(s.server.seen.every((x) => x.method == 'GET'), isTrue);
      expect(s.server.calls('GET', '/v1/orders').single.query, {'state': 'waiting'});
    });
  });

  group('order', () {
    testWidgets('shows the order and the reason from the bot', (t) async {
      await start(t);
      await openOrder(t, idA);
      expect(find.text(Words.orderTitle), findsOneWidget);
      expect(find.text('DEMOA'), findsOneWidget);
      expect(find.text('20-day average crossed above 50-day'), findsOneWidget);
      expect(key('order-confirm'), findsOneWidget);
      expect(key('order-skip'), findsOneWidget);
    });

    testWidgets('a paper market shows fake money on the order screen', (t) async {
      await start(t);
      await openOrder(t, idA);
      expect(key('paper-banner'), findsOneWidget);
      expect(find.text('নকল টাকা'), findsWidgets);
    });

    testWidgets('a market that is not paper shows no fake money banner', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', mode: 'alert', waiting: 2), market('us')]);
      await openOrder(t, idA);
      expect(key('paper-banner'), findsNothing);
    });

    testWidgets('a sell shows the sell label', (t) async {
      await start(t);
      await openOrder(t, idSell);
      expect(find.text(Words.sell), findsWidgets);
    });

    testWidgets('a low balance order shows both amounts and can still be confirmed', (t) async {
      await start(t);
      await tap(t, key('low-balance-$idLow'));
      expect(find.text('Low balance'), findsWidgets);
      expect(find.textContaining('540.15'), findsWidgets);
      expect(find.textContaining('200'), findsWidgets);
      expect(key('order-confirm'), findsOneWidget);
    });

    testWidgets('a blocked order shows its news reason and has no confirm or skip', (t) async {
      await start(t);
      await tap(t, key('blocked-$idBlock'));
      expect(find.text(Words.blockedNote), findsOneWidget);
      expect(find.text('Example headline: trading halted'), findsWidgets);
      expect(key('order-confirm'), findsNothing);
      expect(key('order-skip'), findsNothing);
    });

    testWidgets('an order that went away gives a clear message', (t) async {
      final s = await start(t);
      s.server.orders.removeWhere((o) => o['id'] == idA);
      await tap(t, key('order-$idA'));
      expect(find.text(Words.orderNotFound), findsOneWidget);
    });
  });

  group('confirm', () {
    Future<S> toConfirm(WidgetTester t, {void Function(FakeServer)? tweak}) async {
      final s = await start(t, tweak: tweak);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      return s;
    }

    testWidgets('starts from the suggested shares and the last close', (t) async {
      await toConfirm(t);
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '30');
      expect(t.widget<TextField>(key('price-field')).controller!.text, '330.00');
    });

    testWidgets('the steppers change the shares by 1 and the price by 0.10', (t) async {
      await toConfirm(t);
      await tap(t, key('qty-up'));
      await tap(t, key('qty-up'));
      await tap(t, key('qty-down'));
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '31');
      await tap(t, key('price-up'));
      expect(t.widget<TextField>(key('price-field')).controller!.text, '330.10');
      await tap(t, key('price-down'));
      await tap(t, key('price-down'));
      expect(t.widget<TextField>(key('price-field')).controller!.text, '329.90');
    });

    testWidgets('the shares never go below 1 and the price never below 0', (t) async {
      await toConfirm(t);
      await t.enterText(key('qty-field'), '1');
      await tap(t, key('qty-down'));
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '1');
      await t.enterText(key('price-field'), '0.05');
      await tap(t, key('price-down'));
      expect(t.widget<TextField>(key('price-field')).controller!.text, '0.00');
    });

    testWidgets('the total uses the fee the server reported, and shows when it differs', (t) async {
      await toConfirm(t);
      // 30 x 330.00 x (331.32 / 330.00) = 9,939.60
      expect(t.widget<Text>(key('total')).data, '৳9,940');
      await t.enterText(key('qty-field'), '20');
      await t.pump();
      expect(t.widget<Text>(key('total')).data, '৳6,626');
      expect(find.text(Words.fewerShares(10)), findsOneWidget);
    });

    testWidgets('save sends the filled quantity and price and opens Done', (t) async {
      final s = await toConfirm(t);
      await t.enterText(key('price-field'), '331.50');
      await t.enterText(key('qty-field'), '28');
      await tap(t, key('confirm-save'));
      final call = s.server.calls('POST', '/v1/orders/$idA/confirm').single;
      expect(call.json, {'state': 'filled', 'qty': 28, 'price': 331.5});
      expect(key('done-title'), findsOneWidget);
    });

    testWidgets('a wrong amount sends nothing and says what is wrong', (t) async {
      final s = await toConfirm(t);
      for (final bad in [
        ['0', '330.00'],
        ['-3', '330.00'],
        ['2.5', '330.00'],
        ['abc', '330.00'],
        ['', '330.00'],
        ['30', '0'],
        ['30', 'abc'],
        ['30', ''],
        ['30', '-1'],
        ['1000000001', '330.00'],
        ['30', '1000000001'],
        ['9' * 40, '330.00'],
      ]) {
        await t.enterText(key('qty-field'), bad[0]);
        await t.enterText(key('price-field'), bad[1]);
        await tap(t, key('confirm-save'));
        expect(key('confirm-error'), findsOneWidget, reason: '$bad');
      }
      expect(s.server.calls('POST', '/v1/orders'), isEmpty);
    });

    testWidgets('a double tap sends one request', (t) async {
      final s = await toConfirm(t, tweak: (s) => s.slowConfirm = const Duration(milliseconds: 300));
      await t.ensureVisible(key('confirm-save'));
      await t.tap(key('confirm-save'));
      await t.pump(const Duration(milliseconds: 50));
      await t.tap(key('confirm-save'), warnIfMissed: false);
      await t.pump(const Duration(milliseconds: 50));
      await t.tap(key('confirm-save'), warnIfMissed: false);
      await t.pumpAndSettle(const Duration(seconds: 1));
      expect(s.server.calls('POST', '/v1/orders/$idA/confirm').length, 1);
      expect(key('done-title'), findsOneWidget);
    });

    testWidgets('the server refusing it (409) is shown and the values stay', (t) async {
      final s = await toConfirm(t, tweak: (s) => s.failWith = 'not_allowed');
      await t.enterText(key('qty-field'), '12');
      await tap(t, key('confirm-save'));
      expect(find.text(Words.notAllowed), findsOneWidget);
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '12');
      // and the client can try again
      await tap(t, key('confirm-save'));
      expect(s.server.calls('POST', '/v1/orders/$idA/confirm').length, 2);
      expect(key('done-title'), findsOneWidget);
    });

    testWidgets('no connection while saving says so and keeps the values for another try', (t) async {
      final s = await toConfirm(t);
      await t.enterText(key('qty-field'), '12');
      s.server.offline = true;
      await tap(t, key('confirm-save'));
      expect(find.text(Words.noConnection), findsOneWidget);
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '12');
      s.server.offline = false;
      await tap(t, key('confirm-save'));
      expect(key('done-title'), findsOneWidget);
    });

    testWidgets('a login that expired while saving goes to the login screen', (t) async {
      final s = await toConfirm(t);
      s.server.tokenValid = false;
      await tap(t, key('confirm-save'));
      expect(find.text(Words.loginButton), findsOneWidget);
    });

    testWidgets('a low balance order starts from one share', (t) async {
      await start(t);
      await tap(t, key('low-balance-$idLow'));
      await tap(t, key('order-confirm'));
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '1');
      expect(t.widget<TextField>(key('price-field')).controller!.text, '538.00');
    });

    testWidgets('a paper market shows fake money here too', (t) async {
      await toConfirm(t);
      expect(key('paper-banner'), findsOneWidget);
    });
  });

  group('skip', () {
    Future<S> toSkip(WidgetTester t, {void Function(FakeServer)? tweak}) async {
      final s = await start(t, tweak: tweak);
      await openOrder(t, idA);
      await tap(t, key('order-skip'));
      return s;
    }

    testWidgets('offers the four reasons, the first chosen', (t) async {
      await toSkip(t);
      for (var i = 0; i < 4; i++) {
        expect(find.text(Words.skipReasons[i]), findsOneWidget);
      }
      expect(t.widget<RadioGroup<int>>(key('reasons')).groupValue, 0);
    });

    testWidgets('save sends the chosen reason, then Main no longer lists the order', (t) async {
      final s = await toSkip(t);
      await tap(t, key('reason-2'));
      await tap(t, key('skip-save'));
      expect(s.server.calls('POST', '/v1/orders/$idA/skip').single.json, {'reason': Words.skipReasons[2]});
      expect(find.text(Words.mainTitle(1)), findsOneWidget);
      expect(key('order-$idA'), findsNothing);
    });

    testWidgets('a double tap sends one request', (t) async {
      final s = await toSkip(t, tweak: (s) => s.slowConfirm = const Duration(milliseconds: 300));
      await t.tap(key('skip-save'));
      await t.pump(const Duration(milliseconds: 50));
      await t.tap(key('skip-save'), warnIfMissed: false);
      await t.pumpAndSettle(const Duration(seconds: 1));
      expect(s.server.calls('POST', '/v1/orders/$idA/skip').length, 1);
    });

    testWidgets('the server refusing it (409) is shown', (t) async {
      await toSkip(t, tweak: (s) => s.failWith = 'not_allowed');
      await tap(t, key('skip-save'));
      expect(find.text(Words.notAllowed), findsOneWidget);
    });

    testWidgets('no connection says so', (t) async {
      final s = await toSkip(t);
      s.server.offline = true;
      await tap(t, key('skip-save'));
      expect(find.text(Words.noConnection), findsOneWidget);
    });
  });

  group('done', () {
    testWidgets('shows what the server saved, the cash and the holdings, and offers the next order', (t) async {
      await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      await t.enterText(key('price-field'), '331.50');
      await t.enterText(key('qty-field'), '28');
      await tap(t, key('confirm-save'));
      expect(find.text(Words.doneMore), findsOneWidget); // DEMOC is still waiting
      expect(find.descendant(of: key('done-order'), matching: find.text('DEMOA')), findsOneWidget);
      expect(find.descendant(of: key('done-order'), matching: find.textContaining('28')), findsWidgets);
      expect(find.descendant(of: key('done-order'), matching: find.textContaining('331.50')), findsOneWidget);
      expect(find.descendant(of: key('done-cash'), matching: find.textContaining('80,250')), findsOneWidget);
      expect(key('paper-banner'), findsOneWidget);
      await tap(t, key('done-next'));
      expect(find.text(Words.mainTitle(1)), findsOneWidget);
    });

    testWidgets('with nothing left it says the work is done', (t) async {
      await start(t, tweak: (s) => s.orders = [order(idA)]);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      await tap(t, key('confirm-save'));
      expect(find.text(Words.doneAll), findsOneWidget);
    });
  });

  group('review of PR 13', () {
    const idUs = 'us-2026-12-29-DEMOU-BUY';
    final usOrder = order(idUs, market: 'us', symbol: 'DEMOU', qty: 4, close: 60.0, oneShare: 60.5);

    Future<void> leaveAndComeBack(WidgetTester t) async {
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await t.pumpAndSettle();
    }

    testWidgets('the skip screen shows fake money for a paper market', (t) async {
      await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-skip'));
      expect(key('paper-banner'), findsOneWidget);
    });

    testWidgets('the skip screen shows no banner when the market is not paper', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', mode: 'alert', waiting: 2), market('us', mode: 'off')]);
      await openOrder(t, idA);
      await tap(t, key('order-skip'));
      expect(key('paper-banner'), findsNothing);
    });

    testWidgets('coming back to the app on Main asks the server again', (t) async {
      final s = await start(t);
      expect(find.text('DEMOA'), findsOneWidget);
      s.server.orders = s.server.orders.where((o) => o['id'] != idA).toList();
      final before = s.server.calls('GET', '/v1/orders').length;
      await leaveAndComeBack(t);
      expect(s.server.calls('GET', '/v1/orders').length, before + 1);
      expect(find.text('DEMOA'), findsNothing);
    });

    testWidgets('coming back while an order is open keeps it open and reloads it in place', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      expect(key('order-confirm'), findsOneWidget);
      final before = s.server.calls('GET', '/v1/orders/$idA').length;
      s.server.orders.firstWhere((o) => o['id'] == idA)['state'] = 'filled';
      await leaveAndComeBack(t);
      expect(s.server.calls('GET', '/v1/orders/$idA').length, before + 1);
      expect(key('refresh'), findsNothing); // still on the Order screen, not Main
      expect(find.text('DEMOA'), findsOneWidget);
      expect(key('order-confirm'), findsNothing);
      expect(find.text(Words.alreadyAnswered), findsOneWidget);
    });

    testWidgets('an order reloaded in place that cannot be reached shows the problem and no old order', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      s.server.offline = true;
      await leaveAndComeBack(t);
      expect(find.text(Words.noConnection), findsOneWidget);
      expect(key('refresh'), findsNothing); // still the Order screen
      expect(find.text('DEMOA'), findsNothing);
      expect(key('order-confirm'), findsNothing);
    });

    testWidgets('coming back while Confirm is open keeps Confirm and what was typed, and sends nothing', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      await t.enterText(key('qty-field'), '7');
      await t.enterText(key('price-field'), '331.5');
      await leaveAndComeBack(t);
      expect(key('confirm-save'), findsOneWidget);
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '7');
      expect(t.widget<TextField>(key('price-field')).controller!.text, '331.5');
      expect(s.server.calls('POST', '/v1/orders'), isEmpty);
    });

    testWidgets('coming back while Skip is open keeps Skip and the chosen reason', (t) async {
      await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-skip'));
      await tap(t, key('reason-2'));
      await leaveAndComeBack(t);
      expect(key('skip-save'), findsOneWidget);
      expect(t.widget<RadioGroup<int>>(key('reasons')).groupValue, 2);
    });

    testWidgets('Confirm still saves when the order expired while it was open (a late answer is allowed)', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      s.server.orders.firstWhere((o) => o['id'] == idA)['state'] = 'expired';
      await leaveAndComeBack(t);
      await tap(t, key('confirm-save'));
      expect(s.server.calls('POST', '/v1/orders/$idA/confirm').length, 1);
      expect(key('done-title'), findsOneWidget);
    });

    testWidgets('a 409 after coming back shows the error and keeps what was typed', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      await t.enterText(key('qty-field'), '9');
      await leaveAndComeBack(t);
      s.server.failWith = 'not_allowed';
      await tap(t, key('confirm-save'));
      expect(find.text(Words.notAllowed), findsOneWidget);
      expect(t.widget<TextField>(key('qty-field')).controller!.text, '9');
      expect(key('done-title'), findsNothing);
    });

    testWidgets('a 409 on Skip shows the error and keeps the chosen reason', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-skip'));
      await tap(t, key('reason-1'));
      s.server.failWith = 'not_allowed';
      await tap(t, key('skip-save'));
      expect(find.text(Words.notAllowed), findsOneWidget);
      expect(t.widget<RadioGroup<int>>(key('reasons')).groupValue, 1);
    });

    testWidgets('coming back while logged out sends nothing', (t) async {
      final s = await start(t, token: null);
      await leaveAndComeBack(t);
      expect(s.server.seen, isEmpty);
      expect(find.text(Words.loginButton), findsOneWidget);
    });

    testWidgets('the price label names the currency: taka for BDT, the code for others', (t) async {
      await start(t, tweak: (s) {
        s.markets = [market('dse', waiting: 1), market('us', waiting: 1)];
        s.orders = [order(idA), usOrder];
      });
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      expect(find.text(Words.priceLabel('BDT')), findsOneWidget);
      expect(find.textContaining('USD'), findsNothing);
      await t.tap(find.byIcon(Icons.chevron_left));
      await t.pumpAndSettle();
      await t.tap(find.byIcon(Icons.chevron_left));
      await t.pumpAndSettle();
      await openOrder(t, idUs);
      await tap(t, key('order-confirm'));
      expect(find.text(Words.priceLabel('USD')), findsOneWidget);
      expect(find.textContaining('টাকায়'), findsNothing);
    });

    testWidgets('Bangla digits in the fields are read as numbers and sent as numbers', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      await t.enterText(key('qty-field'), '১২');
      await t.enterText(key('price-field'), '৩৩০.৫০');
      await t.pump();
      expect(t.widget<Text>(key('total')).data, isNot('—'));
      await tap(t, key('confirm-save'));
      final sent = s.server.calls('POST', '/v1/orders/$idA/confirm').single.json;
      expect(sent['qty'], 12);
      expect(sent['price'], 330.5);
    });

    testWidgets('letters and mixed text are still refused', (t) async {
      final s = await start(t);
      await openOrder(t, idA);
      await tap(t, key('order-confirm'));
      await t.enterText(key('qty-field'), '১২x');
      await t.pump();
      expect(t.widget<Text>(key('total')).data, '—');
      await tap(t, key('confirm-save'));
      expect(s.server.calls('POST', '/v1/orders/$idA/confirm'), isEmpty);
    });

    testWidgets('a buy whose news was not checked says so on Order and on Confirm', (t) async {
      await start(t, tweak: (s) => s.orders = [order(idA, newsChecked: false)]);
      await openOrder(t, idA);
      expect(key('news-not-checked'), findsOneWidget);
      await tap(t, key('order-confirm'));
      expect(key('news-not-checked'), findsOneWidget);
    });

    testWidgets('a field that is missing counts as not checked', (t) async {
      await start(t, tweak: (s) => s.orders = [order(idA, newsChecked: null)]);
      await openOrder(t, idA);
      expect(key('news-not-checked'), findsOneWidget);
    });

    testWidgets('a checked buy shows no warning, and a sell never does', (t) async {
      await start(t, tweak: (s) => s.orders = [order(idA), order(idSell, symbol: 'DEMOC', side: 'SELL', newsChecked: false)]);
      await openOrder(t, idA);
      expect(key('news-not-checked'), findsNothing);
      await t.tap(find.byIcon(Icons.chevron_left));
      await t.pumpAndSettle();
      await openOrder(t, idSell);
      expect(key('news-not-checked'), findsNothing);
    });

    test('the app has no web folder', () {
      expect(Directory('web').existsSync(), isFalse);
    });
  });

  group('source rules', () {
    test('no price, amount or advice text is written in the app', () {
      final money = RegExp(r'৳\s*[0-9]|USD\s*[0-9]');
      final number = RegExp("['\"][^'\"\$]*[0-9]+\\.[0-9]{2}[^'\"]*['\"]");
      for (final f in Directory('lib').listSync(recursive: true).whereType<File>().where((f) => f.path.endsWith('.dart'))) {
        final lines = f.readAsLinesSync();
        for (var i = 0; i < lines.length; i++) {
          final l = lines[i];
          if (l.trimLeft().startsWith('//')) continue;
          expect(money.hasMatch(l), isFalse, reason: '${f.path}:${i + 1} writes an amount: $l');
          expect(number.hasMatch(l), isFalse, reason: '${f.path}:${i + 1} writes a price: $l');
        }
      }
    });

    test('the app has no key, no broker address and no way to change a mode or a loss limit', () {
      for (final f in Directory('lib').listSync(recursive: true).whereType<File>().where((f) => f.path.endsWith('.dart'))) {
        final text = f.readAsStringSync().toLowerCase();
        for (final bad in ['api_key', 'apikey', 'alpaca', 'binance.com', '/v1/mode', 'loss-limit']) {
          expect(text.contains(bad), isFalse, reason: '${f.path} contains $bad');
        }
      }
      // The only thing the app may send is login, confirm and skip. Nothing about the mode ever leaves the phone.
      final api = File('lib/src/api.dart').readAsStringSync();
      expect(api.contains("'mode'"), isFalse);
      expect(api.contains("'live'"), isFalse);
      final posts = RegExp(r"_send\(\s*'POST',\s*\[([^\]]*)\]").allMatches(api).map((m) => m.group(1)).toList();
      expect(posts, ["'v1', 'login'", "'v1', 'orders', id, 'confirm'", "'v1', 'orders', id, 'skip'"]);
    });
  });
}
