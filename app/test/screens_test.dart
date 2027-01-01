import 'dart:io';

import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tradebot_app/src/app.dart';
import 'package:tradebot_app/src/links.dart';
import 'package:tradebot_app/src/strings.dart';

import 'fake_server.dart';

const idA = 'dse-2026-12-29-DEMOA-BUY';
const idLow = 'dse-2026-12-29-DEMOB-BUY';
const idSell = 'dse-2026-12-29-DEMOC-SELL';
const idBlock = 'dse-2026-12-29-DEMOD-BUY';
const idBot = 'us-2026-12-29-DEMOL-BUY';

Future<S> start(WidgetTester t, {String? token = goodToken, void Function(FakeServer)? tweak, LinkOpener? opener, DateTime Function()? now}) async {
  t.view.physicalSize = const Size(390, 844);
  t.view.devicePixelRatio = 1.0;
  addTearDown(t.view.resetPhysicalSize);
  addTearDown(t.view.resetDevicePixelRatio);
  final s = setup(token: token);
  tweak?.call(s.server);
  await t.pumpWidget(TradeBotApp(api: s.api, now: now ?? () => DateTime(2026, 12, 28, 9), linkOpener: opener ?? (_) async => true));
  await t.pumpAndSettle();
  return S(s.server, s.tokens, s.api);
}

class S {
  S(this.server, this.tokens, this.api);
  final FakeServer server;
  final dynamic tokens;
  final dynamic api;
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

    testWidgets('while logout waits for the server the button is off and a spinner shows, then the login screen comes', (t) async {
      await start(t, tweak: (s) => s.slowLogout = const Duration(milliseconds: 300));
      expect(key('logout-waiting'), findsNothing);
      await t.tap(key('logout'));
      await t.pump(const Duration(milliseconds: 50));
      expect(key('logout-waiting'), findsOneWidget);
      expect(t.widget<IconButton>(key('logout')).onPressed, isNull);
      await t.pump(const Duration(milliseconds: 400));
      await t.pumpAndSettle();
      expect(find.text(Words.loginButton), findsOneWidget);
      expect(key('logout-waiting'), findsNothing);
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

    testWidgets('Main asks for waiting and filled orders only and never sends anything else', (t) async {
      final s = await start(t);
      expect(s.server.seen.every((x) => x.method == 'GET'), isTrue);
      expect(s.server.calls('GET', '/v1/orders').map((x) => x.query).toList(), [{'state': 'waiting'}, {'state': 'filled'}]);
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

    testWidgets('a sell order gets reasons about selling, and sends the chosen one', (t) async {
      final s = await start(t);
      await openOrder(t, idSell);
      await tap(t, key('order-skip'));
      for (final reason in Words.sellSkipReasons) {
        expect(find.text(reason), findsOneWidget);
      }
      expect(find.text('টাকা কম ছিল'), findsNothing);
      expect(find.text('এই শেয়ার কিনতে চাইনি'), findsNothing);
      await tap(t, key('reason-3'));
      await tap(t, key('skip-save'));
      expect(s.server.calls('POST', '/v1/orders/$idSell/skip').single.json, {'reason': 'এই শেয়ার বেচতে চাইনি'});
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
      expect(s.server.calls('GET', '/v1/orders').length, before + 2); // waiting and filled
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

    test('the app is a website: a web folder and no phone folders with code', () {
      expect(File('web/index.html').existsSync(), isTrue);
      expect(File('android/app/src/main/AndroidManifest.xml').existsSync(), isFalse);
      expect(File('pubspec.yaml').readAsStringSync(), isNot(contains('firebase')));
    });
  });

  group('P4: tabs and Stop', () {
    testWidgets('four tabs open Today, Shares, Result and Safety, each with the Stop button', (t) async {
      await start(t);
      expect(key('stop-button'), findsOneWidget);
      await tap(t, key('tab-shares'));
      expect(find.text(Words.sharesTitle), findsWidgets);
      expect(key('stop-button'), findsOneWidget);
      await tap(t, key('tab-result'));
      expect(find.text(Words.resultTitle), findsWidgets);
      expect(key('stop-button'), findsOneWidget);
      await tap(t, key('tab-safety'));
      expect(find.text(Words.botCannotOrder), findsOneWidget);
      expect(key('stop-button'), findsOneWidget);
      await tap(t, key('tab-today'));
      expect(find.text(Words.mainTitle(2)), findsOneWidget);
    });

    testWidgets('Stop asks first and says what it does before anything is sent', (t) async {
      final s = await start(t);
      await tap(t, key('stop-button'));
      expect(key('stop-ask'), findsOneWidget);
      expect(find.text(Words.noNewOrders), findsOneWidget);
      expect(find.text(Words.sharesStayYours), findsOneWidget);
      expect(find.text(Words.botSellsNothing), findsOneWidget);
      expect(s.server.calls('POST', '/v1/stop'), isEmpty);
    });

    testWidgets('confirming stops all markets, says shares stay yours, and offers the undo', (t) async {
      final s = await start(t);
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      expect(s.server.calls('POST', '/v1/stop').single.json, {'market': 'all'});
      expect(key('stopped-title'), findsOneWidget);
      expect(find.text(Words.sharesStayYours), findsOneWidget);
      expect(find.text(Words.botSellsNothing), findsOneWidget);
      expect(find.text(Words.needPasswordToResume), findsOneWidget);
      expect(key('undo-stop'), findsOneWidget);
    });

    testWidgets('a double tap on Stop sends one request', (t) async {
      final s = await start(t, tweak: (s) => s.slowConfirm = const Duration(milliseconds: 200));
      await tap(t, key('stop-button'));
      await t.tap(key('stop-confirm'));
      await t.tap(key('stop-confirm'), warnIfMissed: false);
      await t.pumpAndSettle(const Duration(seconds: 1));
      expect(s.server.calls('POST', '/v1/stop').length, 1);
    });

    testWidgets('undo sends resume without a password and brings the ask screen back', (t) async {
      final s = await start(t);
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      await tap(t, key('undo-stop'));
      final resumes = s.server.calls('POST', '/v1/resume').toList();
      expect(resumes.length, 2); // one for each market
      expect(resumes.every((r) => !r.json.containsKey('password')), isTrue);
      expect(key('stop-ask'), findsOneWidget);
    });

    testWidgets('an undo that is too late says so and the login stays', (t) async {
      final s = await start(t);
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      s.server.undoOpen = false;
      await tap(t, key('undo-stop'));
      expect(find.text(Words.undoTooLate), findsOneWidget);
      expect(await s.tokens.read(), goodToken);
      expect(key('stopped-title'), findsOneWidget);
    });

    testWidgets('no undo button once the 30 seconds have passed', (t) async {
      await start(t, tweak: (s) => s.undoUntil = '2026-12-28T08:59:00');
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      expect(key('stopped-title'), findsOneWidget);
      expect(key('undo-stop'), findsNothing);
    });

    testWidgets('resuming asks for the password and sends it', (t) async {
      final s = await start(t, tweak: (s) => s.markets = [market('dse', stopped: true), market('us', mode: 'alert', stopped: true)]);
      await tap(t, key('stop-button'));
      expect(key('stopped-title'), findsOneWidget);
      await t.enterText(key('resume-password'), goodPassword);
      await tap(t, key('resume-button'));
      expect(s.server.calls('POST', '/v1/resume').every((r) => r.json['password'] == goodPassword), isTrue);
      expect(key('stop-ask'), findsOneWidget);
    });

    testWidgets('the resume password field hides what is typed', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', stopped: true)]);
      await tap(t, key('stop-button'));
      expect(t.widget<TextField>(key('resume-password')).obscureText, isTrue);
    });

    testWidgets('a wrong password is shown, clears the field, counts and keeps the login', (t) async {
      final s = await start(t, tweak: (s) => s.markets = [market('dse', stopped: true)]);
      await tap(t, key('stop-button'));
      await t.enterText(key('resume-password'), 'wrong-password-123');
      await tap(t, key('resume-button'));
      expect(find.text(Words.wrongPassword), findsOneWidget);
      expect(t.widget<TextField>(key('resume-password')).controller!.text, isEmpty);
      expect(key('stopped-title'), findsOneWidget);
      expect(await s.tokens.read(), goodToken);
    });

    testWidgets('resume with an empty password sends nothing', (t) async {
      final s = await start(t, tweak: (s) => s.markets = [market('dse', stopped: true)]);
      await tap(t, key('stop-button'));
      await tap(t, key('resume-button'));
      expect(s.server.calls('POST', '/v1/resume'), isEmpty);
      expect(find.text(Words.enterPassword), findsOneWidget);
    });

    testWidgets('halted: says the bot stopped itself, shows the value, the stop value and the limit from the server', (t) async {
      final s = await start(t, tweak: (s) => s.markets = [market('dse', halted: true), market('us', mode: 'alert')]);
      await tap(t, key('stop-button'));
      expect(key('halted-title'), findsOneWidget);
      expect(key('halted-dse'), findsOneWidget);
      expect(find.textContaining('৳82,675'), findsOneWidget); // stop_value from the server
      expect(find.text(Words.lossLimitRestarts('20')), findsOneWidget);
      await t.enterText(key('resume-password'), goodPassword);
      await tap(t, key('resume-button'));
      expect(s.server.calls('POST', '/v1/resume').single.json, {'market': 'dse', 'password': goodPassword});
      expect(key('stop-ask'), findsOneWidget);
    });

    testWidgets('Stop with no connection says so and sends nothing twice', (t) async {
      final s = await start(t);
      await tap(t, key('stop-button'));
      s.server.offline = true;
      await tap(t, key('stop-confirm'));
      expect(find.text(Words.noConnection), findsOneWidget);
      expect(key('stopped-title'), findsNothing);
    });
  });

  group('P4: Shares and Share', () {
    testWidgets('lists the shares with profit from the server, the cash, and a paper banner', (t) async {
      await start(t);
      await tap(t, key('tab-shares'));
      expect(find.text('DEMOF'), findsOneWidget);
      expect(find.textContaining('+৳30'), findsOneWidget);
      expect(find.textContaining('৳80,250'), findsWidgets); // cash from /v1/home
      expect(key('paper-banner'), findsOneWidget);
    });

    testWidgets('a share that is to be sold says so', (t) async {
      await start(t, tweak: (s) => s.positions = [Map<String, dynamic>.from(s.positions.first)..['sell_signal'] = true]);
      await tap(t, key('tab-shares'));
      expect(find.text(Words.sellFromTomorrow), findsOneWidget);
    });

    testWidgets('no shares says so for that market', (t) async {
      await start(t, tweak: (s) => s.positions = []);
      await tap(t, key('tab-shares'));
      expect(key('no-shares-dse'), findsOneWidget);
    });

    testWidgets('a loss is red with a minus, not a plus', (t) async {
      await start(t, tweak: (s) => s.positions = [Map<String, dynamic>.from(s.positions.first)..['profit'] = -45.5]);
      await tap(t, key('tab-shares'));
      expect(find.textContaining('−৳46'), findsOneWidget);
      expect(find.textContaining('+৳'), findsNothing);
    });

    testWidgets('no connection shows the problem and no old shares', (t) async {
      final s = await start(t);
      s.server.offline = true;
      await tap(t, key('tab-shares'));
      expect(find.text(Words.noConnection), findsOneWidget);
      expect(find.text('DEMOF'), findsNothing);
    });

    testWidgets('a share opens with its facts, its news, and fake money', (t) async {
      await start(t);
      await tap(t, key('tab-shares'));
      await tap(t, key('share-dse-DEMOF'));
      expect(find.text('DEMOF'), findsWidgets);
      expect(find.text(Words.beforeFees), findsOneWidget);
      expect(find.text('Example share headline'), findsOneWidget);
      expect(find.text('Example market headline'), findsNothing); // only this share's news
      expect(key('paper-banner'), findsOneWidget);
    });

    testWidgets('a share with no news says so', (t) async {
      await start(t, tweak: (s) => s.newsList = []);
      await tap(t, key('tab-shares'));
      await tap(t, key('share-dse-DEMOF'));
      expect(key('share-no-news'), findsOneWidget);
    });
  });

  group('P4: News, links and Claude', () {
    testWidgets('whole-market news comes first, then news per share', (t) async {
      await start(t);
      await tap(t, key('open-news'));
      final market = t.getTopLeft(find.text('Example market headline')).dy;
      final share = t.getTopLeft(find.text('Example share headline')).dy;
      expect(market < share, isTrue);
      expect(find.text(Words.marketNews), findsOneWidget);
      expect(find.text(Words.sharesNews), findsOneWidget);
    });

    testWidgets('no news says so', (t) async {
      await start(t, tweak: (s) => s.newsList = []);
      await tap(t, key('open-news'));
      expect(key('no-news'), findsOneWidget);
    });

    testWidgets('a source link opens in the browser', (t) async {
      final opened = <Uri>[];
      await start(t, opener: (u) async {
        opened.add(u);
        return true;
      }, tweak: (s) => s.newsList = [newsEntry('Example market headline')]);
      await tap(t, key('open-news'));
      await tap(t, key('link-https://example.com/news/1'));
      expect(opened.map((u) => u.toString()), ['https://example.com/news/1']);
    });

    testWidgets('a link that is not https is not offered, and nothing opens', (t) async {
      final opened = <Uri>[];
      await start(t, opener: (u) async {
        opened.add(u);
        return true;
      }, tweak: (s) => s.newsList = [
            newsEntry('Plain http', url: 'http://example.com/a'),
            newsEntry('Script', url: 'javascript:alert(1)'),
          ]);
      await tap(t, key('open-news'));
      expect(find.text('Plain http'), findsOneWidget);
      expect(find.text(Words.readSource), findsNothing);
      expect(opened, isEmpty);
    });

    testWidgets('a link the phone cannot open says so', (t) async {
      await start(t, opener: (u) async => false, tweak: (s) => s.newsList = [newsEntry('Example market headline')]);
      await tap(t, key('open-news'));
      await tap(t, key('link-https://example.com/news/1'));
      expect(find.text(Words.linkFailed), findsOneWidget);
    });

    testWidgets("Claude's opinion shows with its warning label, its links, and changes nothing", (t) async {
      final opened = <Uri>[];
      final s = await start(t, opener: (u) async {
        opened.add(u);
        return true;
      }, tweak: (s) {
        s.orders.first['claude_suggestion'] = {'stance': 'caution', 'text': 'Example text', 'urls': ['https://example.com/news/9']};
      });
      await openOrder(t, idA);
      expect(find.text(Words.claudeLabel), findsOneWidget);
      expect(find.text(Words.stance('caution')), findsOneWidget);
      expect(find.text('Example text'), findsOneWidget);
      expect(key('order-confirm'), findsOneWidget); // the buttons are the same as without the opinion
      await tap(t, key('link-https://example.com/news/9'));
      expect(opened.single.toString(), 'https://example.com/news/9');
      expect(s.server.calls('POST', '/v1'), isEmpty);
    });

    testWidgets('no opinion, no box', (t) async {
      await start(t);
      await openOrder(t, idA);
      expect(key('claude-box'), findsNothing);
    });
  });

  group('P4: Result', () {
    testWidgets('shows that the strategy has not passed, the facts, the curve and fake money', (t) async {
      await start(t);
      await tap(t, key('tab-result'));
      expect(find.text(Words.strategyFailed), findsOneWidget);
      expect(find.text(Words.paperDaysLine(6, 20)), findsOneWidget);
      expect(key('curve'), findsOneWidget);
      expect(find.text(Words.withNews), findsOneWidget);
      expect(find.text(Words.withoutNews), findsOneWidget);
      expect(key('paper-banner'), findsOneWidget);
    });

    testWidgets('a strategy that passed says so', (t) async {
      await start(t, tweak: (s) => s.results['dse']!['backtest_passed'] = true);
      await tap(t, key('tab-result'));
      expect(find.text(Words.strategyPassed), findsOneWidget);
    });

    testWidgets('an empty curve says so instead of drawing', (t) async {
      await start(t, tweak: (s) => s.results['dse']!['curve'] = <Map<String, dynamic>>[]);
      await tap(t, key('tab-result'));
      expect(key('no-curve'), findsOneWidget);
      expect(key('curve'), findsNothing);
    });

    testWidgets('a flat curve (one value) does not crash', (t) async {
      await start(t, tweak: (s) => s.results['dse']!['curve'] = [
            {'date': '2026-12-27', 'with_news': 100.0, 'without_news': 100.0},
            {'date': '2026-12-28', 'with_news': 100.0, 'without_news': 100.0},
          ]);
      await tap(t, key('tab-result'));
      expect(key('curve'), findsOneWidget);
    });

    testWidgets('the chips switch the market', (t) async {
      final s = await start(t);
      await tap(t, key('tab-result'));
      await tap(t, key('market-us'));
      expect(s.server.calls('GET', '/v1/results').map((c) => c.query['market']).toList(), ['dse', 'us']);
    });

    testWidgets('no connection shows the problem and no old result', (t) async {
      final s = await start(t);
      s.server.offline = true;
      await tap(t, key('tab-result'));
      expect(find.text(Words.noConnection), findsOneWidget);
      expect(find.text(Words.strategyFailed), findsNothing);
    });
  });

  group('P4: Safety and the capital limit', () {
    testWidgets('shows the checks, the limits from the server, and no way to change a loss limit', (t) async {
      await start(t);
      await tap(t, key('tab-safety'));
      expect(find.text(Words.botCannotOrder), findsOneWidget);
      expect(find.text(Words.checksDone(1, 6)), findsOneWidget);
      for (final id in ['backtest', 'paper_run', 'client_approval', 'legal_opinion', 'order_route', 'limits_armed']) {
        expect(key('check-$id'), findsOneWidget);
      }
      expect(find.text(Words.dailyLoss('5')), findsOneWidget);
      expect(find.text(Words.totalLoss('20')), findsOneWidget);
      expect(find.text(Words.cannotChangeLimit), findsOneWidget);
      expect(find.byType(TextField), findsNothing); // nothing to type into on this screen
      expect(key('paper-banner'), findsOneWidget);
    });

    testWidgets('the mode the lead asked for is shown when it differs', (t) async {
      await start(t, tweak: (s) => s.safeties['dse']!['requested_mode'] = 'alert');
      await tap(t, key('tab-safety'));
      expect(key('mode-asked'), findsOneWidget);
    });

    testWidgets('a capital limit that is not set says so', (t) async {
      await start(t, tweak: (s) => s.safeties['dse']!['max_capital'] = null);
      await tap(t, key('tab-safety'));
      expect(find.text(Words.capitalNotSet), findsOneWidget);
    });

    Future<S> toCapital(WidgetTester t, {void Function(FakeServer)? tweak}) async {
      final s = await start(t, tweak: tweak);
      await tap(t, key('tab-safety'));
      await tap(t, key('change-capital'));
      return s;
    }

    testWidgets('two steps: nothing is sent until the second yes, and the review shows old and new', (t) async {
      final s = await toCapital(t);
      await t.enterText(key('capital-field'), '7500');
      await t.enterText(key('capital-password'), goodPassword);
      await tap(t, key('capital-review'));
      expect(s.server.calls('POST', '/v1/capital-limit'), isEmpty);
      expect(t.widget<Text>(key('review-old')).data, '৳5,000.00');
      expect(t.widget<Text>(key('review-new')).data, '৳7,500.00');
      expect(find.text(Words.nextRunNote), findsOneWidget);
      expect(find.text(Words.lowerSellsNothing), findsOneWidget);
      await tap(t, key('capital-save'));
      final sent = s.server.calls('POST', '/v1/capital-limit').single.json;
      expect(sent, {'market': 'dse', 'max_capital': 7500, 'password': goodPassword});
      expect(key('capital-done'), findsOneWidget);
      await tap(t, key('capital-close'));
      expect(t.widget<Text>(key('capital-now')).data, '৳7,500'); // reloaded from the server
    });

    testWidgets('the password field hides what is typed', (t) async {
      await toCapital(t);
      expect(t.widget<TextField>(key('capital-password')).obscureText, isTrue);
    });

    testWidgets('going back from the review sends nothing', (t) async {
      final s = await toCapital(t);
      await t.enterText(key('capital-field'), '7500');
      await t.enterText(key('capital-password'), goodPassword);
      await tap(t, key('capital-review'));
      await tap(t, key('capital-back'));
      expect(key('capital-field'), findsOneWidget);
      expect(s.server.calls('POST', '/v1/capital-limit'), isEmpty);
    });

    testWidgets('a wrong password is shown, the password is cleared, and the limit is unchanged', (t) async {
      final s = await toCapital(t);
      await t.enterText(key('capital-field'), '7500');
      await t.enterText(key('capital-password'), 'wrong-password-123');
      await tap(t, key('capital-review'));
      await tap(t, key('capital-save'));
      expect(find.text(Words.wrongPassword), findsOneWidget);
      expect(t.widget<TextField>(key('capital-password')).controller!.text, isEmpty);
      expect(s.server.safeties['dse']!['max_capital'], 5000.0);
      expect(await s.tokens.read(), goodToken);
    });

    testWidgets('an amount of 0, a minus, letters or nothing is refused before anything is sent', (t) async {
      final s = await toCapital(t);
      for (final bad in ['0', '-5', 'abc', '', '1e9', '12.345']) {
        await t.enterText(key('capital-field'), bad);
        await t.enterText(key('capital-password'), goodPassword);
        await tap(t, key('capital-review'));
        expect(find.text(Words.badAmount), findsOneWidget, reason: bad);
      }
      expect(s.server.calls('POST', '/v1/capital-limit'), isEmpty);
    });

    testWidgets('no password, nothing is sent', (t) async {
      final s = await toCapital(t);
      await t.enterText(key('capital-field'), '7500');
      await tap(t, key('capital-review'));
      expect(find.text(Words.enterPassword), findsOneWidget);
      expect(s.server.calls('POST', '/v1/capital-limit'), isEmpty);
    });

    testWidgets('Bangla digits in the amount are read as numbers', (t) async {
      final s = await toCapital(t);
      await t.enterText(key('capital-field'), '৭৫০০');
      await t.enterText(key('capital-password'), goodPassword);
      await tap(t, key('capital-review'));
      await tap(t, key('capital-save'));
      expect(s.server.calls('POST', '/v1/capital-limit').single.json['max_capital'], 7500);
    });

    testWidgets('a double tap on the final yes sends one request', (t) async {
      final s = await toCapital(t, tweak: (s) => s.slowConfirm = const Duration(milliseconds: 200));
      await t.enterText(key('capital-field'), '7500');
      await t.enterText(key('capital-password'), goodPassword);
      await tap(t, key('capital-review'));
      await t.tap(key('capital-save'));
      await t.tap(key('capital-save'), warnIfMissed: false);
      await t.pumpAndSettle(const Duration(seconds: 1));
      expect(s.server.calls('POST', '/v1/capital-limit').length, 1);
    });
  });

  group('review of PR 18', () {
    testWidgets('Stop is still offered when one market is halted and another is running, and it stops all', (t) async {
      final s = await start(t, tweak: (s) => s.markets = [market('dse', halted: true), market('us', mode: 'alert')]);
      await tap(t, key('stop-button'));
      expect(key('halted-title'), findsOneWidget);
      expect(key('stop-ask'), findsOneWidget);
      await tap(t, key('stop-confirm'));
      expect(s.server.calls('POST', '/v1/stop').single.json, {'market': 'all'});
      expect(key('stopped-title'), findsOneWidget);
      expect(key('halted-title'), findsOneWidget);
      expect(key('resume-button'), findsOneWidget);
    });

    testWidgets('a market that is both stopped and halted is listed once and resumed once, with no undo', (t) async {
      final s = await start(t, tweak: (s) => s.markets = [market('dse', stopped: true, halted: true)]);
      await tap(t, key('stop-button'));
      expect(key('halted-dse'), findsOneWidget);
      expect(key('undo-stop'), findsNothing);
      await t.enterText(key('resume-password'), goodPassword);
      await tap(t, key('resume-button'));
      expect(s.server.calls('POST', '/v1/resume').length, 1);
    });

    testWidgets('an undo is refused with 422 after the time: the app says the time is over, the login stays', (t) async {
      final s = await start(t);
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      s.server.undoOpen = false;
      await tap(t, key('undo-stop'));
      expect(find.text(Words.undoTooLate), findsOneWidget);
      expect(await s.tokens.read(), goodToken);
    });

    testWidgets('a failed Stop shows its error under the Stop button, above the password field, when another market is halted', (t) async {
      final s = await start(t, tweak: (s) => s.markets = [market('dse', halted: true), market('us', mode: 'alert')]);
      await tap(t, key('stop-button'));
      s.server.offline = true;
      await tap(t, key('stop-confirm'));
      expect(key('stop-error'), findsOneWidget);
      expect(find.text(Words.noConnection), findsOneWidget);
      expect(t.getTopLeft(key('stop-error')).dy, lessThan(t.getTopLeft(key('resume-password')).dy));
    });

    testWidgets('a failed resume still shows its error under the password field, when another market is running', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', halted: true), market('us', mode: 'alert')]);
      await tap(t, key('stop-button'));
      await t.enterText(key('resume-password'), 'wrong-password-123');
      await tap(t, key('resume-button'));
      expect(key('stop-error'), findsOneWidget);
      expect(find.text(Words.wrongPassword), findsOneWidget);
      expect(t.getTopLeft(key('stop-error')).dy, greaterThan(t.getTopLeft(key('resume-password')).dy));
    });

    testWidgets('the undo button goes away by itself when the 30 seconds pass', (t) async {
      var clock = DateTime(2026, 12, 28, 9);
      await start(t, now: () => clock);
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      expect(key('undo-stop'), findsOneWidget);
      clock = DateTime(2026, 12, 28, 9, 0, 31);
      await t.pump(const Duration(seconds: 31));
      expect(key('undo-stop'), findsNothing);
    });

    testWidgets('the halted view says the money is fake in paper mode, and not in other modes', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', halted: true)]);
      await tap(t, key('stop-button'));
      expect(key('paper-banner'), findsOneWidget);
    });

    testWidgets('no fake-money banner on the halted view of a market that is not in paper mode', (t) async {
      await start(t, tweak: (s) => s.markets = [market('us', mode: 'alert', halted: true)]);
      await tap(t, key('stop-button'));
      expect(key('halted-us'), findsOneWidget);
      expect(key('paper-banner'), findsNothing);
    });

    testWidgets('Today loads again when the Stop screen closes: cancelled orders are no longer waiting', (t) async {
      final s = await start(t);
      expect(find.text('DEMOA'), findsOneWidget);
      final before = s.server.calls('GET', '/v1/orders').length;
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      await tap(t, find.byIcon(Icons.chevron_left));
      expect(s.server.calls('GET', '/v1/orders').length, greaterThan(before));
      expect(find.text('DEMOA'), findsNothing);
    });

    testWidgets('Shares shows when the bot last ran, and a failed run', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', ok: false), market('us', mode: 'alert')]);
      await tap(t, key('tab-shares'));
      expect(key('last-run'), findsOneWidget);
      expect(key('last-run-failed'), findsOneWidget);
    });

    testWidgets('Share shows when the bot last ran, and calls last_close the last closing price, not the price now', (t) async {
      await start(t);
      await tap(t, key('tab-shares'));
      await tap(t, key('share-dse-DEMOF'));
      expect(key('last-run'), findsOneWidget);
      expect(find.text(Words.priceNow), findsNothing);
      expect(find.text(Words.lastClosePrice), findsOneWidget);
    });

    testWidgets('Share shows the failed-run warning of its market', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', ok: false), market('us', mode: 'alert')]);
      await tap(t, key('tab-shares'));
      await tap(t, key('share-dse-DEMOF'));
      expect(key('last-run-failed'), findsOneWidget);
    });

    testWidgets('Result shows when the bot last ran, and the failed run of the chosen market only', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', ok: false), market('us', mode: 'alert')]);
      await tap(t, key('tab-result'));
      expect(key('last-run'), findsOneWidget);
      expect(key('last-run-failed'), findsOneWidget);
      await tap(t, key('market-us'));
      expect(key('last-run'), findsOneWidget);
      expect(key('last-run-failed'), findsNothing);
    });

    testWidgets('Safety shows the new capital limit even when the reply to the change was lost', (t) async {
      final s = await start(t, tweak: (s) => s.loseCapitalReply = true);
      await tap(t, key('tab-safety'));
      await tap(t, key('change-capital'));
      await t.enterText(key('capital-field'), '7500');
      await t.enterText(key('capital-password'), goodPassword);
      await tap(t, key('capital-review'));
      await tap(t, key('capital-save'));
      expect(find.text(Words.noConnection), findsWidgets);
      final before = s.server.calls('GET', '/v1/safety').length;
      await tap(t, find.byIcon(Icons.chevron_left));
      expect(s.server.calls('GET', '/v1/safety').length, greaterThan(before));
      expect(t.widget<Text>(key('capital-now')).data, '৳7,500');
    });
  });

  group('answered orders on Main: where "I did not buy or sell" starts', () {
    void filledA(FakeServer srv) {
      final o = srv.orders.firstWhere((o) => o['id'] == idA);
      o['state'] = 'filled';
      o['filled_qty'] = 20;
      o['filled_price'] = 64.5;
    }

    testWidgets('a filled order is listed after a fresh load, and opens the button', (t) async {
      final s = await start(t, tweak: filledA);
      expect(find.text(Words.answeredTitle), findsOneWidget);
      expect(s.server.calls('GET', '/v1/orders').any((r) => r.query['state'] == 'filled'), isTrue);
      await tap(t, key('answered-$idA'));
      expect(key('order-undo-fill'), findsOneWidget);
    });

    testWidgets('nothing is listed when no order is filled', (t) async {
      await start(t);
      expect(find.text(Words.answeredTitle), findsNothing);
    });

    testWidgets('an order the bot sends itself, and a skipped one, are not listed', (t) async {
      await start(t, tweak: (srv) {
        filledA(srv);
        srv.orders.firstWhere((o) => o['id'] == idA)['needs_confirm'] = false;
        srv.orders.firstWhere((o) => o['id'] == idSell)['state'] = 'skipped';
      });
      expect(key('answered-$idA'), findsNothing);
      expect(key('answered-$idSell'), findsNothing);
      expect(find.text(Words.answeredTitle), findsNothing);
    });

    testWidgets('after "I did not buy" the order leaves the list', (t) async {
      await start(t, tweak: filledA);
      await tap(t, key('answered-$idA'));
      await tap(t, key('order-undo-fill'));
      await tap(t, key('undo-fill-yes'));
      expect(key('answered-$idA'), findsNothing);
      expect(find.text(Words.answeredTitle), findsNothing);
    });

    testWidgets('a tap outside the question does not close it', (t) async {
      final s = await start(t, tweak: filledA);
      await tap(t, key('answered-$idA'));
      await tap(t, key('order-undo-fill'));
      await t.tapAt(const Offset(5, 5));
      await t.pumpAndSettle();
      expect(find.text(Words.undoFillAsk), findsOneWidget);
      expect(s.server.calls('POST', '/v1/orders/$idA/skip'), isEmpty);
    });
  });

  group('skip on a filled order: I did not buy or sell', () {
    Future<S> openFilled(WidgetTester t, {String id = idA, String side = 'BUY', bool needsConfirm = true, String news = 'buy', String? tapKey, void Function(FakeServer)? tweak}) async {
      final s = await start(t, tweak: tweak);
      // The list on Main still shows it as waiting. The order has been answered since, so the server says filled.
      final o = s.server.orders.firstWhere((o) => o['id'] == id);
      o['state'] = 'filled';
      o['filled_qty'] = 20;
      o['filled_price'] = 64.5;
      o['needs_confirm'] = needsConfirm;
      o['news_result'] = news;
      await tap(t, key(tapKey ?? 'order-$id'));
      return s;
    }

    testWidgets('a filled buy shows what was answered and a button "I did not actually buy"', (t) async {
      await openFilled(t);
      expect(find.text(Words.alreadyAnswered), findsOneWidget);
      expect(find.textContaining('20'), findsWidgets);
      expect(t.widget<Text>(find.descendant(of: key('order-undo-fill'), matching: find.byType(Text))).data, Words.notBought);
    });

    testWidgets('a filled sell says "I did not actually sell"', (t) async {
      await openFilled(t, id: idSell, side: 'SELL', news: 'sell');
      expect(t.widget<Text>(find.descendant(of: key('order-undo-fill'), matching: find.byType(Text))).data, Words.notSold);
    });

    testWidgets('a waiting order has no such button', (t) async {
      await start(t);
      await openOrder(t, idA);
      expect(key('order-undo-fill'), findsNothing);
    });

    testWidgets('an order that the bot sends itself has no button, also when filled', (t) async {
      await openFilled(t, needsConfirm: false);
      expect(key('order-undo-fill'), findsNothing);
    });

    testWidgets('a skipped order has no button', (t) async {
      final s = await start(t);
      final o = s.server.orders.firstWhere((o) => o['id'] == idA);
      o['state'] = 'skipped';
      await openOrder(t, idA);
      expect(key('order-undo-fill'), findsNothing);
    });

    testWidgets('a filled order that news had blocked can still be taken back', (t) async {
      await openFilled(t, id: idBlock, news: 'block', tapKey: 'blocked-$idBlock');
      expect(key('order-undo-fill'), findsOneWidget);
    });

    testWidgets('the button asks once, and nothing is sent before the yes', (t) async {
      final s = await openFilled(t);
      await tap(t, key('order-undo-fill'));
      expect(find.text(Words.undoFillAsk), findsOneWidget);
      expect(s.server.calls('POST', '/v1/orders/$idA/skip'), isEmpty);
      await tap(t, key('undo-fill-no'));
      expect(s.server.calls('POST', '/v1/orders/$idA/skip'), isEmpty);
      expect(key('order-undo-fill'), findsOneWidget);
    });

    testWidgets('yes sends one skip with no reason, and the app goes back to Main', (t) async {
      final s = await openFilled(t);
      await tap(t, key('order-undo-fill'));
      await tap(t, key('undo-fill-yes'));
      final sent = s.server.calls('POST', '/v1/orders/$idA/skip');
      expect(sent.length, 1);
      expect(sent.single.json, <String, dynamic>{});
      final saved = s.server.orders.firstWhere((o) => o['id'] == idA);
      expect((saved['state'], saved['filled_qty'], saved['filled_price']), ('skipped', 0, null));
      expect(key('refresh'), findsOneWidget); // Main
    });

    testWidgets('a double tap on yes sends one request', (t) async {
      final s = await openFilled(t, tweak: (s) => s.slowConfirm = const Duration(milliseconds: 200));
      await tap(t, key('order-undo-fill'));
      await t.tap(key('undo-fill-yes'));
      await t.tap(key('undo-fill-yes'), warnIfMissed: false);
      await t.pumpAndSettle(const Duration(seconds: 1));
      expect(s.server.calls('POST', '/v1/orders/$idA/skip').length, 1);
    });

    testWidgets('a refusal (409) shows an error and keeps the order as it is', (t) async {
      final s = await openFilled(t);
      await tap(t, key('order-undo-fill'));
      s.server.failWith = 'not_allowed';
      await tap(t, key('undo-fill-yes'));
      expect(find.text(Words.notAllowed), findsOneWidget);
      expect(key('order-undo-fill'), findsOneWidget);
      expect(s.server.orders.firstWhere((o) => o['id'] == idA)['state'], 'filled');
    });
  });

  group('a stopped or halted market is said on the screens, not only on the Stop screen', () {
    testWidgets('Main names the stopped markets and says that nothing is sold', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', stopped: true), market('us', mode: 'alert', stopped: true)]);
      expect(key('stopped-notice'), findsOneWidget);
      expect(find.text(Words.stoppedNotice('DSE, US শেয়ার')), findsOneWidget);
      expect(find.text(Words.silentSellsNothing), findsOneWidget);
    });

    testWidgets('only the stopped market is named', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse'), market('us', mode: 'alert', stopped: true)]);
      expect(find.text(Words.stoppedNotice('US শেয়ার')), findsOneWidget);
    });

    testWidgets('nothing is said while every market runs', (t) async {
      await start(t);
      expect(key('stopped-notice'), findsNothing);
      expect(key('halted-notice'), findsNothing);
    });

    testWidgets('a halt by the loss limit says that nothing new is bought, and points to the sell orders', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', halted: true)]);
      expect(find.text(Words.haltedNotice('DSE')), findsOneWidget);
      expect(find.text(Words.haltedSellYours), findsOneWidget);
      expect(find.text(Words.silentSellsNothing), findsNothing); // the bot does ask to sell after a halt
      expect(key('stopped-notice'), findsNothing);
    });

    testWidgets('halted and stopped says only the stop: Stop gives no sell order', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', stopped: true, halted: true)]);
      expect(find.text(Words.stoppedNotice('DSE')), findsOneWidget);
      expect(find.text(Words.silentSellsNothing), findsOneWidget);
      expect(key('halted-notice'), findsNothing);
      expect(find.text(Words.haltedSellYours), findsNothing);
    });

    testWidgets('Shares and Result say it too', (t) async {
      await start(t, tweak: (s) => s.markets = [market('dse', stopped: true)]);
      await tap(t, key('tab-shares'));
      expect(key('stopped-notice'), findsOneWidget);
      await tap(t, key('tab-result'));
      expect(key('stopped-notice'), findsOneWidget);
    });

    testWidgets('after Stop and back, Main shows it', (t) async {
      await start(t);
      await tap(t, key('stop-button'));
      await tap(t, key('stop-confirm'));
      await tap(t, find.text(Words.back));
      expect(key('stopped-notice'), findsOneWidget);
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
      // The only things the app may send are login, confirm, skip, stop, resume and the capital limit.
      // Nothing about the mode or a loss limit ever leaves the app.
      final api = File('lib/src/api.dart').readAsStringSync();
      expect(api.contains("'mode'"), isFalse);
      expect(api.contains("'live'"), isFalse);
      final posts = RegExp(r"_send\(\s*'POST',\s*\[([^\]]*)\]").allMatches(api).map((m) => m.group(1)).toList();
      expect(posts, [
        "'v1', 'login'",
        "'v1', 'orders', id, 'confirm'",
        "'v1', 'orders', id, 'skip'",
        "'v1', 'stop'",
        "'v1', 'resume'",
        "'v1', 'capital-limit'",
      ]);
    });
  });
}
