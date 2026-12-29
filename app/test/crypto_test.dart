// Crypto (binance) is not like shares: the quantity may have up to 6 decimals, a price may be tiny, and
// `one_share_cost` is the smallest order, not the price of one coin (docs/API.md). Every value here is invented.
import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tradebot_app/src/format.dart';
import 'package:tradebot_app/src/strings.dart';

import 'fake_server.dart';
import 'screens_test.dart' show key, openOrder, start, tap;

const idC = 'binance-2026-12-29-BTC-BUY';
const idT = 'binance-2026-12-29-TINY-BUY';

Map<String, dynamic> btc({num qty = 0.015, double close = 90000.0, bool low = false}) => order(idC,
    market: 'binance', symbol: 'BTC', qty: qty, close: close, low: low, oneShare: 10.04, available: low ? 5.0 : 2000.0);

void main() {
  test('a quantity never shows an exponent or loses decimals', () {
    expect(qtyText(30), '30');
    expect(qtyText(30.0), '30');
    expect(qtyText(0.015), '0.015');
    expect(qtyText(0.000001), '0.000001');
    expect(qtyText(1.5), '1.5');
  });

  test('a cheap coin price keeps its decimals; a normal price keeps two', () {
    expect(coinPrice(0.0000123), '0.0000123');
    expect(coinPrice(90000.0), '90000.00');
    expect(coinPrice(0.5), '0.50');
  });

  testWidgets('Main shows the fraction, the coin word and an amount from the coin price', (t) async {
    await start(t, tweak: (s) => s.orders.add(btc()));
    expect(find.text('0.015'), findsOneWidget);
    expect(find.text(Words.coinsUnit), findsOneWidget);
    expect(find.text('${Words.aboutAmount} USD 1,350.00'), findsOneWidget);
  });

  testWidgets('Order shows the fraction and coins, not shares', (t) async {
    await start(t, tweak: (s) => s.orders.add(btc()));
    await openOrder(t, idC);
    expect(find.text('0.015 ${Words.coinsUnit}'), findsOneWidget);
    expect(find.textContaining(Words.sharesUnit), findsNothing);
    expect(find.text('USD 1,350.00'), findsOneWidget);
  });

  testWidgets('a low balance coin order speaks of the smallest order, not of one share', (t) async {
    await start(t, tweak: (s) => s.orders.add(btc(qty: 0, low: true)));
    final card = key('low-balance-$idC'); // the share orders of the fake server keep their own wording
    expect(find.descendant(of: card, matching: find.textContaining(Words.smallestOrder)), findsOneWidget);
    expect(find.descendant(of: card, matching: find.textContaining(Words.oneShareCost)), findsNothing);
  });

  testWidgets('Confirm keeps the fraction, has no plus and minus, and sends it unchanged', (t) async {
    final s = await start(t, tweak: (s) => s.orders.add(btc()));
    await openOrder(t, idC);
    await tap(t, key('order-confirm'));
    expect(t.widget<TextField>(key('qty-field')).controller!.text, '0.015');
    expect(t.widget<TextField>(key('price-field')).controller!.text, '90000.00');
    expect(key('qty-up'), findsNothing);
    expect(key('price-up'), findsNothing);
    expect(t.widget<Text>(key('total')).data, 'USD 1,350.00');
    expect(find.text(Words.withoutFee), findsOneWidget);
    await tap(t, key('confirm-save'));
    final sent = s.server.calls('POST', '/v1/orders/$idC/confirm').single.json;
    expect(sent, {'state': 'filled', 'qty': 0.015, 'price': 90000.0});
  });

  testWidgets('Confirm accepts Bangla digits with a decimal point and refuses a seventh decimal', (t) async {
    final s = await start(t, tweak: (s) => s.orders.add(btc()));
    await openOrder(t, idC);
    await tap(t, key('order-confirm'));
    await t.enterText(key('qty-field'), '0.0000001');
    await tap(t, key('confirm-save'));
    expect(find.text(Words.badCoinQty), findsOneWidget);
    expect(s.server.calls('POST', '/v1/orders/$idC/confirm'), isEmpty);
    await t.enterText(key('qty-field'), '০.০১২৫');
    await tap(t, key('confirm-save'));
    expect(s.server.calls('POST', '/v1/orders/$idC/confirm').single.json['qty'], 0.0125);
  });

  testWidgets('a cheap coin keeps its price all the way to the server', (t) async {
    final s = await start(t, tweak: (s) => s.orders.add(order(idT,
        market: 'binance', symbol: 'TINY', qty: 1000000, close: 0.0000123, oneShare: 10.04, available: 2000.0)));
    await openOrder(t, idT);
    await tap(t, key('order-confirm'));
    expect(t.widget<TextField>(key('price-field')).controller!.text, '0.0000123');
    await tap(t, key('confirm-save'));
    expect(s.server.calls('POST', '/v1/orders/$idT/confirm').single.json['price'], 0.0000123);
  });

  testWidgets('a share order still takes whole numbers only and keeps its buttons', (t) async {
    final s = await start(t);
    await openOrder(t, 'dse-2026-12-29-DEMOA-BUY');
    await tap(t, key('order-confirm'));
    expect(key('qty-up'), findsOneWidget);
    await t.enterText(key('qty-field'), '1.5');
    await tap(t, key('confirm-save'));
    expect(find.text(Words.badQty), findsOneWidget);
    expect(s.server.calls('POST', '/v1/orders/dse-2026-12-29-DEMOA-BUY/confirm'), isEmpty);
  });
}
