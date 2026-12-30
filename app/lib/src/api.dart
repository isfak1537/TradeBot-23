import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import 'models.dart';
import 'token_store.dart';

/// Everything that can go wrong when talking to the server. Messages never hold a password or a token.
abstract class ApiException implements Exception {
  const ApiException();
}

/// The phone cannot reach the server (no network, server down, too slow).
class NoConnection extends ApiException {
  const NoConnection();
  @override
  String toString() => 'NoConnection';
}

/// The token is missing, wrong or expired (401 on a logged-in call). The stored token is already removed.
class LoginExpired extends ApiException {
  const LoginExpired();
  @override
  String toString() => 'LoginExpired';
}

/// The 30 second undo is over: a resume without a password is refused with 422 `invalid`.
class UndoTimeOver extends ApiException {
  const UndoTimeOver();
  @override
  String toString() => 'UndoTimeOver';
}

/// Wrong name or password at login (401).
class WrongLogin extends ApiException {
  const WrongLogin();
  @override
  String toString() => 'WrongLogin';
}

/// The password typed for Resume or the capital limit is wrong (401), and the login itself is still good.
class WrongPassword extends ApiException {
  const WrongPassword();
  @override
  String toString() => 'WrongPassword';
}

/// 429: too many failed logins.
class TooManyAttempts extends ApiException {
  const TooManyAttempts();
  @override
  String toString() => 'TooManyAttempts';
}

/// Any other refusal or a broken answer. `code` is the server's error code, for example `not_allowed`.
class ApiProblem extends ApiException {
  const ApiProblem(this.status, this.code);
  final int status;
  final String code;
  @override
  String toString() => 'ApiProblem($status, $code)';
}

class ApiClient {
  ApiClient({
    required this.baseUrl,
    required http.Client client,
    required this.tokens,
    this.timeout = const Duration(seconds: 15),
    this.logoutTimeout = const Duration(seconds: 5),
  }) : _http = client;

  final Uri baseUrl;
  final TokenStore tokens;
  final Duration timeout;
  final Duration logoutTimeout;
  final http.Client _http;

  Uri _uri(List<String> segments, [Map<String, String>? query]) => baseUrl.replace(
        pathSegments: [...baseUrl.pathSegments.where((s) => s.isNotEmpty), ...segments],
        queryParameters: (query == null || query.isEmpty) ? null : query,
      );

  Future<Map<String, dynamic>> _send(
    String method,
    List<String> segments, {
    Map<String, String>? query,
    Map<String, dynamic>? body,
    bool loggedIn = true,
    bool passwordCall = false,
  }) async {
    final headers = {'Accept': 'application/json', if (body != null) 'Content-Type': 'application/json; charset=utf-8'};
    if (loggedIn) {
      final token = await tokens.read();
      if (token == null) throw const LoginExpired(); // not even sent
      headers['Authorization'] = 'Bearer $token';
    }
    final request = http.Request(method, _uri(segments, query))..headers.addAll(headers);
    if (body != null) request.body = jsonEncode(body);

    http.Response response;
    try {
      response = await http.Response.fromStream(await _http.send(request).timeout(timeout)).timeout(timeout);
    } catch (_) {
      // Any failure of the network itself: no connection, a lookup that failed, a timeout.
      throw const NoConnection();
    }

    final status = response.statusCode;
    if (status == 401) {
      if (!loggedIn) throw const WrongLogin();
      // A call that carries the password also answers 401 when the password is wrong, with the same text as an
      // expired token. So ask a harmless question: if the token is still good, it was the password.
      if (passwordCall && await _tokenStillGood()) throw const WrongPassword();
      await tokens.clear();
      throw const LoginExpired();
    }
    if (status == 429) throw const TooManyAttempts();
    final json = _decode(response);
    if (status >= 200 && status < 300) {
      if (json == null) throw ApiProblem(status, 'bad_answer');
      return json;
    }
    final error = json?['error'];
    final code = error is Map && error['code'] is String ? error['code'] as String : 'server_error';
    throw ApiProblem(status, code);
  }

  Future<bool> _tokenStillGood() async {
    final token = await tokens.read();
    if (token == null) return false;
    try {
      final r = await _http
          .send(http.Request('GET', _uri(['v1', 'home']))..headers.addAll({'Accept': 'application/json', 'Authorization': 'Bearer $token'}))
          .timeout(timeout);
      await r.stream.drain<void>();
      return r.statusCode != 401;
    } catch (_) {
      return true; // cannot tell: keep the login, the password is the more likely cause
    }
  }

  Map<String, dynamic>? _decode(http.Response r) {
    try {
      final value = jsonDecode(utf8.decode(r.bodyBytes, allowMalformed: true));
      return value is Map<String, dynamic> ? value : null;
    } on FormatException {
      return null;
    }
  }

  T _read<T>(int status, T Function() build) {
    try {
      return build();
    } on TypeError {
      throw ApiProblem(status, 'bad_answer');
    } on FormatException {
      throw ApiProblem(status, 'bad_answer');
    }
  }

  Future<void> login(String username, String password) async {
    final json = await _send('POST', ['v1', 'login'], body: {'username': username, 'password': password}, loggedIn: false);
    final token = json['token'];
    if (token is! String || token.isEmpty) throw const ApiProblem(200, 'bad_answer');
    await tokens.write(token);
    final expires = json['expires_at'];
    if (expires is String) await tokens.setLoginExpiry(expires);
  }

  /// This phone for notifications. `installationId` comes from Firebase.
  Future<void> registerDevice(String installationId) async {
    await _send('POST', ['v1', 'devices'], body: {'installation_id': installationId, 'platform': 'android'});
  }

  /// True when the last [logout] got no answer at all: no internet, or too slow.
  bool lastLogoutOffline = false;

  /// True when the last [logout] was refused (401, an expired token): the server removed no phone.
  bool lastLogoutPhoneStays = false;

  /// Logs out: tells the server to cancel this token and, with the installation id, to stop notifications to this
  /// phone (`POST /v1/logout`), then removes the token from the phone. The token is removed whatever the answer, so
  /// the client can always leave. Returns true when the server was told (or had already refused the token), false when
  /// it could not be told; then the logout is kept for [retryLogout]. `logoutTimeout` is the most it waits in all.
  Future<bool> logout() async {
    lastLogoutOffline = false;
    lastLogoutPhoneStays = false;
    final token = await tokens.read();
    if (token == null) return true; // nothing to cancel
    var told = false;
    try {
      final id = await tokens.installationId();
      final status = await _sendLogout(token, id);
      lastLogoutOffline = status == null;
      // A refused token needs no second try. But only 200 means that the server removed this phone.
      told = status == 200 || status == 401;
      lastLogoutPhoneStays = status == 401 && id != null;
      // Without an id this phone gets no notifications, so there is no reason to keep the token.
      if (!told && id != null) await tokens.setPendingLogout(PendingLogout(token, id, await tokens.loginExpiry()));
    } finally {
      await tokens.clear();
    }
    return told;
  }

  /// Sends a logout that the server has not heard of yet. The kept token is used for nothing else, and is deleted once
  /// the server has answered or the token has expired. After a new login the id is left out: this phone stays on.
  /// Returns true when the client has to be told that notifications may still come: nobody is logged in, and the
  /// phone could not be removed because the token is expired or refused.
  Future<bool> retryLogout(DateTime now) async {
    final pending = await tokens.pendingLogout();
    if (pending == null) return false;
    final loggedOut = await tokens.read() == null;
    var phoneStays = loggedOut;
    if (!pending.expired(now)) {
      final status = await _sendLogout(pending.token, loggedOut ? pending.installationId : null);
      if (status != 200 && status != 401) return false;
      phoneStays = loggedOut && status == 401;
    }
    await tokens.setPendingLogout(null);
    return phoneStays;
  }

  /// The HTTP status of the answer, or null when there is none.
  Future<int?> _sendLogout(String token, String? installationId) async {
    try {
      final request = http.Request('POST', _uri(['v1', 'logout']))
        ..headers.addAll({'Accept': 'application/json', 'Authorization': 'Bearer $token'});
      if (installationId != null) {
        request.headers['Content-Type'] = 'application/json; charset=utf-8';
        request.body = jsonEncode({'installation_id': installationId});
      }
      // One time limit for the whole call, the answer and its body together.
      final response = await Future<http.Response>(() async => http.Response.fromStream(await _http.send(request))).timeout(logoutTimeout);
      return response.statusCode;
    } catch (_) {
      return null;
    }
  }

  Future<List<MarketHome>> home() async {
    final json = await _send('GET', ['v1', 'home']);
    return _read(200, () => [for (final m in json['markets'] as List<dynamic>) MarketHome.fromJson(m as Map<String, dynamic>)]);
  }

  Future<List<Order>> orders({String? state, String? market}) async {
    final json = await _send('GET', ['v1', 'orders'], query: {'state': ?state, 'market': ?market});
    return _read(200, () => [for (final o in json['orders'] as List<dynamic>) Order.fromJson(o as Map<String, dynamic>)]);
  }

  Future<Order> order(String id) async {
    final json = await _send('GET', ['v1', 'orders', id]);
    return _read(200, () => Order.fromJson(json));
  }

  Future<Order> confirmFilled(String id, num qty, double price) async {
    final json = await _send('POST', ['v1', 'orders', id, 'confirm'], body: {'state': 'filled', 'qty': qty, 'price': price});
    return _read(200, () => Order.fromJson(json));
  }

  /// On a filled order, skip means "I did not buy or sell" and needs no reason.
  Future<Order> skip(String id, [String? reason]) async {
    final json = await _send('POST', ['v1', 'orders', id, 'skip'], body: {'reason': ?reason});
    return _read(200, () => Order.fromJson(json));
  }

  /// Stop silences buy and sell signals. It sells nothing. `market` is one market or `all`.
  Future<StopResult> stop(String market) async {
    final json = await _send('POST', ['v1', 'stop'], body: {'market': market});
    return _read(200, () => StopResult.fromJson(json));
  }

  /// Without a password this is the 30 second undo. With one it is a resume.
  Future<void> resume(String market, {String? password}) async {
    final Map<String, dynamic> json;
    try {
      json = await _send('POST', ['v1', 'resume'], body: {'market': market, 'password': ?password}, passwordCall: true);
    } on ApiProblem catch (e) {
      // After the 30 seconds the server asks for the password: a resume without one is 422 `invalid` (not 401).
      if (password == null && e.status == 422) throw const UndoTimeOver();
      rethrow;
    }
    _read(200, () => json['market'] as String);
  }

  Future<Safety> safety(String market) async {
    final json = await _send('GET', ['v1', 'safety'], query: {'market': market});
    return _read(200, () => Safety.fromJson(json));
  }

  Future<CapitalLimitResult> setCapitalLimit(String market, num amount, String password) async {
    final json = await _send('POST', ['v1', 'capital-limit'],
        body: {'market': market, 'max_capital': amount, 'password': password}, passwordCall: true);
    return _read(200, () => CapitalLimitResult.fromJson(json));
  }

  Future<List<NewsItem>> news({String? market, String? symbol}) async {
    final json = await _send('GET', ['v1', 'news'], query: {'market': ?market, 'symbol': ?symbol});
    return _read(200, () => [for (final n in json['news'] as List<dynamic>) NewsItem.fromJson(n as Map<String, dynamic>)]);
  }

  Future<Results> results(String market) async {
    final json = await _send('GET', ['v1', 'results'], query: {'market': market});
    return _read(200, () => Results.fromJson(json));
  }

  Future<List<Position>> positions({String? market}) async {
    final json = await _send('GET', ['v1', 'positions'], query: {'market': ?market});
    return _read(200, () => [for (final p in json['positions'] as List<dynamic>) Position.fromJson(p as Map<String, dynamic>)]);
  }
}
