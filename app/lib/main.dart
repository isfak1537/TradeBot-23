import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';
import 'package:http/http.dart' as http;

import 'src/api.dart';
import 'src/app.dart';
import 'src/config.dart';
import 'src/strings.dart';
import 'src/token_store.dart';

/// Empty when the server itself serves the website; otherwise `--dart-define=API_URL=https://...` (see README.md).
const _apiUrl = String.fromEnvironment('API_URL');

Future<void> main() async {
  final Uri base;
  try {
    base = parseApiUrl(apiAddress(_apiUrl, web: kIsWeb, page: Uri.base));
  } on ApiUrlError {
    runApp(const MaterialApp(home: Scaffold(body: Center(child: Padding(padding: EdgeInsets.all(24), child: Text(Words.badServerAddress, textAlign: TextAlign.center))))));
    return;
  }
  WidgetsFlutterBinding.ensureInitialized();
  runApp(TradeBotApp(api: ApiClient(baseUrl: base, client: http.Client(), tokens: SecureTokenStore())));
}
