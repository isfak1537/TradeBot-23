import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Where the login token is kept. It is the only secret the app holds. It is removed at logout.
abstract class TokenStore {
  Future<String?> read();
  Future<void> write(String token);
  Future<void> clear();

  /// True from a logout until Firebase has been told that this phone wants no more notifications.
  Future<bool> unregisterPending();
  Future<void> setUnregisterPending(bool pending);
}

/// The phone's secure storage (Keychain on iPhone, encrypted storage on Android).
class SecureTokenStore implements TokenStore {
  SecureTokenStore([FlutterSecureStorage? storage]) : _storage = storage ?? const FlutterSecureStorage();

  static const _key = 'login_token';
  static const _pendingKey = 'push_unregister_pending';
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
}

/// For tests only.
class MemoryTokenStore implements TokenStore {
  MemoryTokenStore([this._token]);

  String? _token;
  bool _pending = false;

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
}
