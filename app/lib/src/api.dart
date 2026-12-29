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

/// Wrong name or password at login (401).
class WrongLogin extends ApiException {
  const WrongLogin();
  @override
  String toString() => 'WrongLogin';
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
  }

  /// Logs out: tells the server to cancel this token (`POST /v1/logout`, no body), then removes the token from the
  /// phone. The token is removed whatever the answer, so the client can always leave. Returns true when the server
  /// was told (or had already refused the token), false when it could not be told (no connection, too slow, 5xx).
  Future<bool> logout() async {
    final token = await tokens.read();
    if (token == null) return true; // nothing to cancel
    var told = false;
    try {
      final request = http.Request('POST', _uri(['v1', 'logout']))
        ..headers.addAll({'Accept': 'application/json', 'Authorization': 'Bearer $token'});
      final response = await http.Response.fromStream(await _http.send(request).timeout(logoutTimeout)).timeout(logoutTimeout);
      // 200 = cancelled. 401 = the server already refuses this token, so nothing is left to cancel.
      told = response.statusCode == 200 || response.statusCode == 401;
    } catch (_) {
      told = false;
    } finally {
      await tokens.clear();
    }
    return told;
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

  Future<Order> confirmFilled(String id, int qty, double price) async {
    final json = await _send('POST', ['v1', 'orders', id, 'confirm'], body: {'state': 'filled', 'qty': qty, 'price': price});
    return _read(200, () => Order.fromJson(json));
  }

  Future<Order> skip(String id, String reason) async {
    final json = await _send('POST', ['v1', 'orders', id, 'skip'], body: {'reason': reason});
    return _read(200, () => Order.fromJson(json));
  }

  Future<List<Position>> positions({String? market}) async {
    final json = await _send('GET', ['v1', 'positions'], query: {'market': ?market});
    return _read(200, () => [for (final p in json['positions'] as List<dynamic>) Position.fromJson(p as Map<String, dynamic>)]);
  }
}
