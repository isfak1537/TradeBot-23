import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:tradebot_app/src/api.dart';
import 'package:tradebot_app/src/config.dart';
import 'package:tradebot_app/src/links.dart';
import 'package:tradebot_app/src/token_store.dart';

import 'fake_server.dart';

void main() {
  group('server address', () {
    test('https is accepted', () {
      expect(parseApiUrl('https://api.example.com').toString(), 'https://api.example.com');
      expect(parseApiUrl('https://api.example.com:8443/base').port, 8443);
    });

    test('plain http is accepted only for this computer', () {
      for (final ok in ['http://localhost:8000', 'http://127.0.0.1:8000', 'http://[::1]:8000', 'http://LOCALHOST:8000']) {
        expect(() => parseApiUrl(ok), returnsNormally, reason: ok);
      }
      for (final bad in [
        'http://api.example.com',
        'http://192.168.1.5:8000',
        'http://localhost.evil.example',
        'http://127.0.0.1.evil.example',
        'http://10.0.2.2:8000',
      ]) {
        expect(() => parseApiUrl(bad), throwsA(isA<ApiUrlError>()), reason: bad);
      }
    });

    test('empty, unknown scheme, no host and a password inside the address are refused', () {
      for (final bad in ['', '   ', 'ftp://example.com', 'example.com', 'https://', 'https://user:pw@example.com', 'https://user@example.com', 'javascript:alert(1)']) {
        expect(() => parseApiUrl(bad), throwsA(isA<ApiUrlError>()), reason: bad);
      }
    });

    test('the error message never repeats the address', () {
      try {
        parseApiUrl('http://secret-host.example');
        fail('should throw');
      } on ApiUrlError catch (e) {
        expect(e.toString(), isNot(contains('secret-host')));
      }
    });
  });

  group('token store', () {
    setUp(() => FlutterSecureStorage.setMockInitialValues({}));

    test('secure store writes, reads and clears', () async {
      final store = SecureTokenStore();
      expect(await store.read(), isNull);
      await store.write('abc');
      expect(await store.read(), 'abc');
      await store.clear();
      expect(await store.read(), isNull);
    });

    test('an empty stored token counts as no token', () async {
      FlutterSecureStorage.setMockInitialValues({'login_token': ''});
      expect(await SecureTokenStore().read(), isNull);
    });
  });

  group('api client', () {
    test('login sends the name and password once and keeps only the token', () async {
      final s = setup();
      await s.api.login(goodUser, goodPassword);
      expect(await s.tokens.read(), goodToken);
      final call = s.server.calls('POST', '/v1/login').single;
      expect(call.json, {'username': goodUser, 'password': goodPassword});
      expect(call.headers.containsKey('authorization'), isFalse);
      expect(call.headers['content-type'], contains('application/json'));
    });

    test('a wrong password gives WrongLogin and stores nothing', () async {
      final s = setup();
      await expectLater(s.api.login(goodUser, 'wrong-password-123'), throwsA(isA<WrongLogin>()));
      expect(await s.tokens.read(), isNull);
    });

    test('too many failed logins gives TooManyAttempts', () async {
      final s = setup()..server.tooMany = true;
      await expectLater(s.api.login(goodUser, goodPassword), throwsA(isA<TooManyAttempts>()));
    });

    test('every later call carries the token', () async {
      final s = setup(token: goodToken);
      await s.api.home();
      await s.api.orders(state: 'waiting');
      expect(s.server.seen.map((x) => x.headers['authorization']), everyElement('Bearer $goodToken'));
      expect(s.server.seen[1].query, {'state': 'waiting'});
    });

    test('no token stored: the call is not even sent, and the answer is LoginExpired', () async {
      final s = setup();
      await expectLater(s.api.home(), throwsA(isA<LoginExpired>()));
      expect(s.server.seen, isEmpty);
    });

    test('a 401 clears the stored token and gives LoginExpired', () async {
      final s = setup(token: goodToken)..server.tokenValid = false;
      await expectLater(s.api.home(), throwsA(isA<LoginExpired>()));
      expect(await s.tokens.read(), isNull);
    });

    test('no network gives NoConnection for both kinds of failure', () async {
      for (final socket in [false, true]) {
        final s = setup(token: goodToken)
          ..server.offline = true
          ..server.throwSocket = socket;
        await expectLater(s.api.home(), throwsA(isA<NoConnection>()), reason: 'socket=$socket');
        await expectLater(s.api.login(goodUser, goodPassword), throwsA(isA<NoConnection>()));
        expect(await s.tokens.read(), goodToken, reason: 'a lost connection must not log the client out');
      }
    });

    test('home and orders are read into models', () async {
      final s = setup(token: goodToken);
      final home = await s.api.home();
      expect(home.map((m) => m.market), ['dse', 'us']);
      expect(home.first.mode, 'paper');
      expect(home.first.lastRun.ok, isTrue);
      expect(home.first.lastRun.finishedAt, '2026-12-28T15:02:00+06:00');
      final orders = await s.api.orders(state: 'waiting');
      expect(orders.length, 5);
      final low = orders.firstWhere((o) => o.lowBalance);
      expect((low.suggestedQty, low.available, low.oneShareCost), (0, 200.0, 540.15));
      final sell = orders.firstWhere((o) => o.side == 'SELL');
      expect((sell.available, sell.oneShareCost), (null, null));
    });

    test('confirm sends exactly the filled quantity and price', () async {
      final s = setup(token: goodToken);
      final done = await s.api.confirmFilled('dse-2026-12-29-DEMOA-BUY', 30, 331.5);
      expect(s.server.calls('POST', '/v1/orders/dse-2026-12-29-DEMOA-BUY/confirm').single.json,
          {'state': 'filled', 'qty': 30, 'price': 331.5});
      expect((done.state, done.filledQty, done.filledPrice), ('filled', 30, 331.5));
    });

    test('skip sends the reason', () async {
      final s = setup(token: goodToken);
      await s.api.skip('dse-2026-12-29-DEMOA-BUY', 'Price moved too much');
      expect(s.server.calls('POST', '/v1/orders/dse-2026-12-29-DEMOA-BUY/skip').single.json, {'reason': 'Price moved too much'});
    });

    test('an order id is encoded in the path', () async {
      final s = setup(token: goodToken);
      await expectLater(s.api.order('a/b c?x=1'), throwsA(isA<ApiProblem>()));
      expect(s.server.seen.single.path, isNot(contains(' ')));
      expect(s.server.seen.single.query, isEmpty);
    });

    test('a 409 gives ApiProblem with the code, and the message is kept', () async {
      final s = setup(token: goodToken)..server.failWith = 'not_allowed';
      try {
        await s.api.skip('dse-2026-12-29-DEMOA-BUY', 'x');
        fail('should throw');
      } on ApiProblem catch (e) {
        expect(e.status, 409);
        expect(e.code, 'not_allowed');
      }
    });

    test('an answer that is not JSON gives ApiProblem, never a crash', () async {
      for (final garbage in ['<html>Bad gateway</html>', '', '[1, 2', 'null']) {
        final s = setup(token: goodToken)..server.garbage = garbage;
        await expectLater(s.api.home(), throwsA(isA<ApiProblem>()), reason: garbage);
        await expectLater(s.api.orders(), throwsA(isA<ApiProblem>()), reason: garbage);
        expect(await s.tokens.read(), goodToken);
      }
    });

    test('a server error (500) gives ApiProblem and keeps the login', () async {
      final s = setup(token: goodToken)..server.garbage = 'oops';
      await expectLater(s.api.confirmFilled('x', 1, 1.0), throwsA(isA<ApiProblem>()));
      expect(await s.tokens.read(), goodToken);
    });

    test('logout tells the server once, with the token and no body, then removes the token', () async {
      final s = setup(token: goodToken);
      expect(await s.api.logout(), isTrue);
      final sent = s.server.calls('POST', '/v1/logout').single;
      expect(sent.headers['authorization'], 'Bearer $goodToken');
      expect(sent.body, isEmpty);
      expect(s.server.seen.length, 1);
      expect(await s.tokens.read(), isNull);
      expect(s.server.revoked, isTrue);
    });

    test('logout with no connection still removes the token and says the server was not told', () async {
      final s = setup(token: goodToken);
      s.server.offline = true;
      expect(await s.api.logout(), isFalse);
      expect(await s.tokens.read(), isNull);
    });

    test('logout when the server breaks (500) still removes the token and says the server was not told', () async {
      final s = setup(token: goodToken);
      s.server.failLogoutWith = 500;
      expect(await s.api.logout(), isFalse);
      expect(await s.tokens.read(), isNull);
    });

    test('logout when the server is too slow gives up after its short time and still removes the token', () async {
      final server = FakeServer()..slowLogout = const Duration(seconds: 2);
      final tokens = MemoryTokenStore(goodToken);
      final api = ApiClient(baseUrl: base, client: server.client, tokens: tokens, logoutTimeout: const Duration(milliseconds: 50));
      expect(await api.logout(), isFalse);
      expect(await tokens.read(), isNull);
    });

    test('logout has one time limit for the whole call, not one for the answer and one for its body', () async {
      // The answer starts after 150 ms and its body ends after 150 ms more: 300 ms in all. With a limit of 200 ms
      // the call must give up. Two separate limits of 200 ms would each pass and wait the full 300 ms.
      final tokens = MemoryTokenStore(goodToken);
      final api = ApiClient(baseUrl: base, client: _SlowBodyClient(), tokens: tokens, logoutTimeout: const Duration(milliseconds: 200));
      expect(await api.logout(), isFalse);
      expect(await tokens.read(), isNull);
    });

    test('logout of a token the server already refuses counts as told, and the token is removed', () async {
      final s = setup(token: goodToken);
      s.server.tokenValid = false;
      expect(await s.api.logout(), isTrue);
      expect(await s.tokens.read(), isNull);
    });

    test('logout with no token stored sends nothing', () async {
      final s = setup();
      expect(await s.api.logout(), isTrue);
      expect(s.server.seen, isEmpty);
    });

    test('the password is never part of a later request or a thrown error', () async {
      final s = setup();
      Object? error;
      try {
        await s.api.login(goodUser, 'wrong-password-secret-xyz');
      } catch (e) {
        error = e;
      }
      expect(error.toString(), isNot(contains('wrong-password-secret-xyz')));
      final s2 = setup(token: goodToken);
      await s2.api.home();
      expect(s2.server.seen.map((x) => x.body + x.path + x.query.toString()), isNot(contains(contains(goodPassword))));
    });
  });

  group('P4 calls', () {
    test('a wrong password on resume says WrongPassword and keeps the login', () async {
      final s = setup(token: goodToken);
      await expectLater(s.api.resume('dse', password: 'not-the-password'), throwsA(isA<WrongPassword>()));
      expect(await s.tokens.read(), goodToken);
    });

    test('a 401 from resume when the token itself is no good is LoginExpired and removes the token', () async {
      final s = setup(token: goodToken);
      s.server.tokenValid = false;
      await expectLater(s.api.resume('dse', password: goodPassword), throwsA(isA<LoginExpired>()));
      expect(await s.tokens.read(), isNull);
    });

    test('a wrong password on the capital limit keeps the login too', () async {
      final s = setup(token: goodToken);
      await expectLater(s.api.setCapitalLimit('dse', 5000, 'wrong-password-123'), throwsA(isA<WrongPassword>()));
      expect(await s.tokens.read(), goodToken);
    });

    test('skip without a reason sends an empty body, and the order comes back with nothing filled', () async {
      final s = setup(token: goodToken);
      final o = s.server.orders.firstWhere((o) => o['id'] == 'dse-2026-12-29-DEMOA-BUY');
      o['state'] = 'filled';
      o['filled_qty'] = 20;
      o['filled_price'] = 64.5;
      final order = await s.api.skip('dse-2026-12-29-DEMOA-BUY');
      expect(s.server.calls('POST', '/v1/orders/dse-2026-12-29-DEMOA-BUY/skip').single.json, <String, dynamic>{});
      expect((order.state, order.filledQty, order.filledPrice), ('skipped', 0, null));
    });

    test('resume with no password is the undo, and it is refused late without logging out', () async {
      final s = setup(token: goodToken);
      await s.api.resume('dse');
      s.server.undoOpen = false;
      // The real server answers 422 here (server/app.py), not 401: told apart from a wrong password.
      await expectLater(s.api.resume('dse'), throwsA(isA<UndoTimeOver>()));
      expect(await s.tokens.read(), goodToken);
    });

    test('the password is sent only to resume and the capital limit, and never appears in a thrown error', () async {
      final s = setup(token: goodToken);
      await s.api.setCapitalLimit('dse', 5000, goodPassword);
      await s.api.resume('dse', password: goodPassword);
      await s.api.stop('all');
      await s.api.safety('dse');
      await s.api.news();
      await s.api.results('dse');
      for (final seen in s.server.seen) {
        final withPassword = seen.path == '/v1/capital-limit' || (seen.path == '/v1/resume');
        expect(seen.body.contains(goodPassword), withPassword ? isTrue : isFalse, reason: seen.path);
        expect(seen.query.values.any((v) => v.contains(goodPassword)), isFalse);
      }
      try {
        await s.api.setCapitalLimit('dse', 5000, 'wrong-password-123');
      } catch (e) {
        expect(e.toString().contains('wrong-password-123'), isFalse);
      }
    });

    test('stop, safety, news and results are read from the right paths', () async {
      final s = setup(token: goodToken);
      final r = await s.api.stop('all');
      expect(r.stopped, isTrue);
      expect(s.server.calls('POST', '/v1/stop').single.json, {'market': 'all'});
      expect((await s.api.safety('dse')).checks.length, 6);
      expect((await s.api.news(market: 'dse', symbol: 'DEMOF')).single.symbol, 'DEMOF');
      expect(s.server.calls('GET', '/v1/news').single.query, {'market': 'dse', 'symbol': 'DEMOF'});
      expect((await s.api.results('dse')).curve.length, 2);
    });
  });

  group('links', () {
    test('only plain https addresses are opened', () {
      expect(safeLink('https://example.com/news/1'), isNotNull);
      for (final bad in [
        null,
        '',
        'http://example.com/news/1',
        'javascript:alert(1)',
        'file:///etc/passwd',
        'intent://x#Intent;scheme=https;end',
        'https://user:pw@example.com/',
        'https:///no-host',
        'example.com/no-scheme',
        'https://example.com/${'a' * 2100}',
      ]) {
        expect(safeLink(bad), isNull, reason: '$bad');
      }
    });
  });
}

/// An answer whose start and whose body both come slowly.
class _SlowBodyClient extends http.BaseClient {
  @override
  Future<http.StreamedResponse> send(http.BaseRequest request) async {
    await Future<void>.delayed(const Duration(milliseconds: 150));
    final body = Future<List<int>>.delayed(const Duration(milliseconds: 150), () => utf8.encode('{"logged_out": true}')).asStream();
    return http.StreamedResponse(body, 200, headers: {'content-type': 'application/json'});
  }
}
