// A stand-in for the real server, so no test touches the internet. It follows docs/API.md.
// Every symbol, price and headline is invented.
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:tradebot_app/src/api.dart';
import 'package:tradebot_app/src/token_store.dart';

const goodToken = 'test-token-not-real';
const goodUser = 'client';
const goodPassword = 'example-only-password';
final base = Uri.parse('https://api.example.com');

Map<String, dynamic> order(
  String id, {
  String market = 'dse',
  String symbol = 'DEMOA',
  String side = 'BUY',
  String state = 'waiting',
  num qty = 30,
  double close = 330.0,
  bool low = false,
  double? available = 10000.0,
  double? oneShare = 331.32,
  String news = 'buy',
  bool needsConfirm = true,
  num filledQty = 0,
  double? filledPrice,
  String reason = '20-day average crossed above 50-day',
  String? newsReason,
  List<Map<String, dynamic>> newsItems = const [],
  bool? newsChecked = true,
}) =>
    {
      'id': id,
      'market': market,
      'currency': market == 'us' || market == 'binance' ? 'USD' : 'BDT',
      'trade_date': '2026-12-29',
      'symbol': symbol,
      'side': side,
      'suggested_qty': qty,
      'last_close': close,
      'low_balance': low,
      'available': side == 'BUY' ? available : null,
      'one_share_cost': side == 'BUY' ? oneShare : null,
      'state': state,
      'filled_qty': filledQty,
      'filled_price': filledPrice,
      'news_result': news,
      'needs_confirm': needsConfirm,
      'reason': reason,
      'news_reason': newsReason,
      'news_checked': ?newsChecked,
      'news': newsItems,
      'claude_suggestion': null,
    };

Map<String, dynamic> market(String name,
        {String mode = 'paper', bool ok = true, int waiting = 0, bool stopped = false, bool halted = false}) =>
    {
      'market': name,
      'currency': name == 'us' ? 'USD' : 'BDT',
      'mode': mode,
      'stopped': stopped,
      'halted': halted,
      'prices_date': '2026-12-28',
      'value': 100450.0,
      'cash': 80250.0,
      'change_pct': 0.45,
      'orders_waiting': waiting,
      'last_run': {
        'ok': ok,
        'finished_at': '2026-12-28T15:02:00+06:00',
        'message': ok ? '' : 'Data check failed',
      },
    };

Map<String, dynamic> safety(String name, {String mode = 'paper'}) => {
      'market': name,
      'currency': name == 'us' ? 'USD' : 'BDT',
      'mode': mode,
      'requested_mode': mode,
      'max_capital': 5000.0,
      'capital_used': 1200.0,
      'daily_loss_limit_pct': 5.0,
      'total_loss_limit_pct': 20.0,
      'stop_value': 82675.0,
      'paper_days': 6,
      'paper_days_required': 20,
      'checks': [
        {'id': 'backtest', 'ok': false},
        {'id': 'paper_run', 'ok': false},
        {'id': 'client_approval', 'ok': false},
        {'id': 'legal_opinion', 'ok': false},
        {'id': 'order_route', 'ok': false},
        {'id': 'limits_armed', 'ok': true},
      ],
      'checked_at': '2026-12-28T15:02:00+06:00',
    };

Map<String, dynamic> resultsFor(String name) => {
      'market': name,
      'currency': name == 'us' ? 'USD' : 'BDT',
      'mode': 'paper',
      'start_value': 100000.0,
      'value': 100450.0,
      'change_pct': 0.45,
      'trades': 4,
      'wins': 1,
      'max_drawdown_pct': -1.2,
      'paper_days': 6,
      'paper_days_required': 20,
      'backtest_passed': false,
      'curve': [
        {'date': '2026-12-27', 'with_news': 100200.0, 'without_news': 100150.0},
        {'date': '2026-12-28', 'with_news': 100450.0, 'without_news': 100300.0},
      ],
    };

Map<String, dynamic> newsEntry(String headline,
        {String? symbol, String event = 'other', String direction = 'neutral', String url = 'https://example.com/news/1'}) =>
    {
      'market': 'dse',
      'symbol': symbol,
      'headline': headline,
      'event': event,
      'direction': direction,
      'url': url,
      'published': '2026-12-27',
      'checked_at': '2026-12-28T15:01:00+06:00',
    };

class Seen {
  Seen(this.method, this.path, this.query, this.headers, this.body);
  final String method;
  final String path;
  final Map<String, String> query;
  final Map<String, String> headers;
  final String body;
  Map<String, dynamic> get json => body.isEmpty ? {} : jsonDecode(body) as Map<String, dynamic>;
}

class FakeServer {
  FakeServer() {
    client = MockClient(_handle);
  }

  late final MockClient client;
  final List<Seen> seen = [];

  bool offline = false;
  bool throwSocket = false; // true: throw dart:io SocketException, false: http.ClientException
  bool tokenValid = true;
  bool tooMany = false;
  bool revoked = false; // set by a logout, like the real server cancelling the token
  Duration? slowLogout;
  int? failLogoutWith; // answer the logout with this status, for example 500
  String? garbage; // when set, every logged-in answer is this text instead of JSON
  String? failWith; // e.g. 'not_allowed': answer the next confirm/skip with 409
  Duration? slowConfirm;
  String undoUntil = '2026-12-28T09:00:30'; // the app's test clock is 2026-12-28 09:00
  bool undoOpen = true;
  bool loseCapitalReply = false;

  List<Map<String, dynamic>> markets = [market('dse', waiting: 2), market('us', mode: 'alert')];
  List<Map<String, dynamic>> orders = [
    order('dse-2026-12-29-DEMOA-BUY', symbol: 'DEMOA'),
    order('dse-2026-12-29-DEMOB-BUY',
        symbol: 'DEMOB', qty: 0, close: 538.0, low: true, available: 200.0, oneShare: 540.15),
    order('dse-2026-12-29-DEMOC-SELL', symbol: 'DEMOC', side: 'SELL', qty: 15, close: 120.0, news: 'sell'),
    order('dse-2026-12-29-DEMOD-BUY',
        symbol: 'DEMOD', qty: 10, close: 75.0, news: 'block', newsReason: 'Example headline: trading halted'),
    order('us-2026-12-29-DEMOL-BUY', market: 'us', symbol: 'DEMOL', qty: 4, close: 60.0, needsConfirm: false),
  ];
  Map<String, Map<String, dynamic>> safeties = {
    'dse': safety('dse'),
    'us': safety('us', mode: 'alert'),
  };
  Map<String, Map<String, dynamic>> results = {
    'dse': resultsFor('dse'),
    'us': resultsFor('us'),
  };
  List<Map<String, dynamic>> newsList = [
    newsEntry('Example market headline', event: 'market_move', direction: 'bad'),
    newsEntry('Example share headline', symbol: 'DEMOF', event: 'earnings', direction: 'good'),
  ];
  List<Map<String, dynamic>> positions = [
    {
      'market': 'dse',
      'currency': 'BDT',
      'symbol': 'DEMOF',
      'qty': 20,
      'avg_price': 150.5,
      'last_close': 152.0,
      'bought_on': '2026-12-22',
      'profit': 30.0,
      'sell_signal': false,
    }
  ];

  Iterable<Seen> calls(String method, String pathStart) =>
      seen.where((s) => s.method == method && s.path.startsWith(pathStart));

  http.Response _json(Object body, [int status = 200]) =>
      http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json; charset=utf-8'});

  http.Response _error(int status, String code, String message) =>
      _json({'error': {'code': code, 'message': message}}, status);

  Future<http.Response> _handle(http.Request r) async {
    seen.add(Seen(r.method, r.url.path, r.url.queryParameters, r.headers, r.body));
    if (offline) {
      if (throwSocket) throw const SocketException('Network is unreachable');
      throw http.ClientException('Failed host lookup');
    }
    final path = r.url.path;
    if (path == '/v1/login') {
      if (tooMany) return _error(429, 'too_many_attempts', 'Too many failed logins. Try again later');
      final body = jsonDecode(r.body) as Map<String, dynamic>;
      if (body['username'] == goodUser && body['password'] == goodPassword) {
        return _json({'token': goodToken, 'expires_at': '2026-12-28T23:00:00+06:00'});
      }
      return _error(401, 'unauthorized', 'Login required or token no longer valid');
    }
    if (!tokenValid || revoked || r.headers['authorization'] != 'Bearer $goodToken') {
      return _error(401, 'unauthorized', 'Login required or token no longer valid');
    }
    if (r.method == 'POST' && path == '/v1/logout') {
      if (slowLogout != null) await Future<void>.delayed(slowLogout!);
      if (failLogoutWith != null) return _error(failLogoutWith!, 'server_error', 'Something broke');
      revoked = true;
      return _json({'logged_out': true});
    }
    if (garbage != null) return http.Response(garbage!, 200);
    if (r.method == 'GET' && path == '/v1/home') return _json({'markets': markets});
    if (r.method == 'GET' && path == '/v1/orders') {
      final q = r.url.queryParameters;
      return _json({
        'orders': orders
            .where((o) => (q['state'] == null || o['state'] == q['state']) && (q['market'] == null || o['market'] == q['market']))
            .toList()
      });
    }
    if (r.method == 'GET' && path == '/v1/positions') {
      final m = r.url.queryParameters['market'];
      return _json({'positions': positions.where((p) => m == null || p['market'] == m).toList()});
    }
    if (r.method == 'POST' && path == '/v1/devices') return _json({'registered': true});
    if (r.method == 'POST' && path == '/v1/stop') {
      final body = jsonDecode(r.body) as Map<String, dynamic>;
      for (final m in markets) {
        if (body['market'] == 'all' || body['market'] == m['market']) {
          m['stopped'] = true;
          for (final o in orders.where((o) => o['market'] == m['market'] && o['state'] == 'waiting')) {
            o['state'] = 'expired';
          }
        }
      }
      return _json({'market': body['market'], 'stopped': true, 'undo_until': undoUntil});
    }
    if (r.method == 'POST' && path == '/v1/resume') {
      final body = jsonDecode(r.body) as Map<String, dynamic>;
      final password = body['password'];
      // Like the real server (server/app.py): after the undo time, a resume without a password is 422, a wrong password is 401.
      if (password == null && !undoOpen) return _error(422, 'invalid', 'A field is missing or wrong: password');
      if (password != null && password != goodPassword) return _error(401, 'unauthorized', 'Login required or token no longer valid');
      final m = markets.firstWhere((m) => m['market'] == body['market']);
      m['stopped'] = false;
      m['halted'] = false;
      return _json({'market': m['market'], 'stopped': false, 'halted': false});
    }
    if (r.method == 'GET' && path == '/v1/safety') {
      final s = safeties[r.url.queryParameters['market']];
      return s == null ? _error(404, 'not_found', 'Not found') : _json(s);
    }
    if (r.method == 'POST' && path == '/v1/capital-limit') {
      final body = jsonDecode(r.body) as Map<String, dynamic>;
      if (body['password'] != goodPassword) return _error(401, 'unauthorized', 'Login required or token no longer valid');
      if (body['max_capital'] is! num || (body['max_capital'] as num) <= 0) return _error(422, 'invalid', 'A field is missing or wrong');
      safeties[body['market']]!['max_capital'] = (body['max_capital'] as num).toDouble();
      if (loseCapitalReply) throw http.ClientException('reply lost'); // the change was made, the answer never arrived
      return _json({'market': body['market'], 'currency': safeties[body['market']]!['currency'], 'max_capital': (body['max_capital'] as num).toDouble(), 'changed_at': '2026-12-28T09:00:00+06:00'});
    }
    if (r.method == 'GET' && path == '/v1/news') {
      final q = r.url.queryParameters;
      return _json({'news': newsList.where((n) => (q['market'] == null || n['market'] == q['market']) && (q['symbol'] == null || n['symbol'] == q['symbol'])).toList()});
    }
    if (r.method == 'GET' && path == '/v1/results') {
      final x = results[r.url.queryParameters['market']];
      return x == null ? _error(404, 'not_found', 'Not found') : _json(x);
    }
    final one = RegExp(r'^/v1/orders/([^/]+)(?:/(confirm|skip))?$').firstMatch(path);
    if (one != null) {
      final found = orders.where((o) => o['id'] == one.group(1));
      if (found.isEmpty) return _error(404, 'not_found', 'Order not found');
      final o = found.first;
      if (r.method == 'GET' && one.group(2) == null) return _json(o);
      if (r.method == 'POST' && slowConfirm != null) await Future<void>.delayed(slowConfirm!);
      if (failWith != null) {
        final code = failWith!;
        failWith = null;
        return _error(409, code, 'The order or market state does not allow it');
      }
      final body = r.body.isEmpty ? <String, dynamic>{} : jsonDecode(r.body) as Map<String, dynamic>;
      if (one.group(2) == 'confirm') {
        if (body['state'] == 'filled') {
          o['state'] = 'filled';
          o['filled_qty'] = body['qty'];
          o['filled_price'] = (body['price'] as num).toDouble();
        } else {
          o['state'] = 'placed';
        }
        return _json(o);
      }
      if (one.group(2) == 'skip') {
        // Like the real server: on a filled order this means "I did not buy or sell", so nothing is filled any more.
        o['state'] = 'skipped';
        o['filled_qty'] = 0;
        o['filled_price'] = null;
        return _json(o);
      }
    }
    return _error(404, 'not_found', 'Not found');
  }
}

/// An ApiClient wired to a FakeServer and an in-memory token store.
({ApiClient api, FakeServer server, MemoryTokenStore tokens}) setup({String? token}) {
  final server = FakeServer();
  final tokens = MemoryTokenStore(token);
  return (api: ApiClient(baseUrl: base, client: server.client, tokens: tokens), server: server, tokens: tokens);
}
