import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// A logout the server has not heard of yet. The old token is kept only to send that logout, and opens no page.
class PendingLogout {
  const PendingLogout(this.token, this.installationId, this.expiresAt);

  final String token;
  final String installationId;

  /// When the token stops working by itself, as the server wrote it at login. Null: not known.
  final String? expiresAt;

  bool expired(DateTime now) {
    final end = expiresAt == null ? null : DateTime.tryParse(expiresAt!);
    return end != null && !now.isBefore(end);
  }
}

/// Where the login token is kept. It is the only secret the app holds. It is removed at logout; when the server could
/// not be told, a copy waits as a [PendingLogout] until it is told or the token expires.
abstract class TokenStore {
  Future<String?> read();
  Future<void> write(String token);
  Future<void> clear();

  /// True from a logout until Firebase has been told that this phone wants no more notifications.
  Future<bool> unregisterPending();
  Future<void> setUnregisterPending(bool pending);

  /// The Firebase installation id of this phone, once known. Logout sends it.
  Future<String?> installationId();
  Future<void> setInstallationId(String id);

  Future<String?> loginExpiry();
  Future<void> setLoginExpiry(String expiresAt);

  Future<PendingLogout?> pendingLogout();
  Future<void> setPendingLogout(PendingLogout? pending);
}

/// The phone's secure storage (Keychain on iPhone, encrypted storage on Android).
class SecureTokenStore implements TokenStore {
  SecureTokenStore([FlutterSecureStorage? storage]) : _storage = storage ?? const FlutterSecureStorage();

  static const _key = 'login_token';
  static const _pendingKey = 'push_unregister_pending';
  static const _idKey = 'installation_id';
  static const _expiryKey = 'login_expires_at';
  static const _logoutKey = 'pending_logout';
  final FlutterSecureStorage _storage;

  @override
  Future<String?> read() async {
    final value = await _storage.read(key: _key);
    return (value == null || value.isEmpty) ? null : value;
  }

  @override
  Future<void> write(String token) => _storage.write(key: _key, value: token);

  @override
  Future<void> clear() => _storage.delete(key: _key);

  @override
  Future<bool> unregisterPending() async => await _storage.read(key: _pendingKey) == 'yes';

  @override
  Future<void> setUnregisterPending(bool pending) =>
      pending ? _storage.write(key: _pendingKey, value: 'yes') : _storage.delete(key: _pendingKey);

  @override
  Future<String?> installationId() => _storage.read(key: _idKey);

  @override
  Future<void> setInstallationId(String id) => _storage.write(key: _idKey, value: id);

  @override
  Future<String?> loginExpiry() => _storage.read(key: _expiryKey);

  @override
  Future<void> setLoginExpiry(String expiresAt) => _storage.write(key: _expiryKey, value: expiresAt);

  @override
  Future<PendingLogout?> pendingLogout() async {
    final value = await _storage.read(key: _logoutKey);
    if (value == null) return null;
    try {
      final json = jsonDecode(value) as Map<String, dynamic>;
      return PendingLogout(json['token'] as String, json['id'] as String, json['expires_at'] as String?);
    } catch (_) {
      await _storage.delete(key: _logoutKey); // unreadable: it can never be sent
      return null;
    }
  }

  @override
  Future<void> setPendingLogout(PendingLogout? pending) => pending == null
      ? _storage.delete(key: _logoutKey)
      : _storage.write(key: _logoutKey, value: jsonEncode({'token': pending.token, 'id': pending.installationId, 'expires_at': pending.expiresAt}));
}

/// For tests only.
class MemoryTokenStore implements TokenStore {
  MemoryTokenStore([this._token]);

  String? _token;
  bool _pending = false;
  String? _installationId, _loginExpiry;
  PendingLogout? _pendingLogout;

  @override
  Future<String?> read() async => _token;

  @override
  Future<void> write(String token) async => _token = token;

  @override
  Future<void> clear() async => _token = null;

  @override
  Future<bool> unregisterPending() async => _pending;

  @override
  Future<void> setUnregisterPending(bool pending) async => _pending = pending;

  @override
  Future<String?> installationId() async => _installationId;

  @override
  Future<void> setInstallationId(String id) async => _installationId = id;

  @override
  Future<String?> loginExpiry() async => _loginExpiry;

  @override
  Future<void> setLoginExpiry(String expiresAt) async => _loginExpiry = expiresAt;

  @override
  Future<PendingLogout?> pendingLogout() async => _pendingLogout;

  @override
  Future<void> setPendingLogout(PendingLogout? pending) async => _pendingLogout = pending;
}
