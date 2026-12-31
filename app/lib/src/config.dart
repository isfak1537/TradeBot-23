/// The server address comes from `--dart-define=API_URL=...` when the app is built.
/// Only HTTPS is allowed. Plain http is allowed only for this computer, while developing.
class ApiUrlError implements Exception {
  const ApiUrlError();

  // The message never repeats the address, in case it is private.
  @override
  String toString() => 'The server address must be https, or http for localhost only';
}

const _thisComputer = {'localhost', '127.0.0.1', '::1'};

/// A website with no address built in talks to the server it was loaded from.
String apiAddress(String defined, {required bool web, required Uri page}) => defined.trim().isEmpty && web ? page.origin : defined;

Uri parseApiUrl(String raw) {
  final text = raw.trim();
  final uri = Uri.tryParse(text);
  if (uri == null || uri.host.isEmpty || uri.userInfo.isNotEmpty) throw const ApiUrlError();
  final scheme = uri.scheme.toLowerCase();
  if (scheme == 'https') return uri;
  if (scheme == 'http' && _thisComputer.contains(uri.host.toLowerCase())) return uri;
  throw const ApiUrlError();
}
