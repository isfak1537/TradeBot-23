// The app as a website: where its server is, and how it looks on a wide screen. All data is invented.
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:tradebot_app/src/config.dart';

import 'screens_test.dart' show key, start;

void main() {
  group('the server address', () {
    final page = Uri.parse('https://trade.example.com/index.html');

    test('a website with no address built in uses the server it came from', () {
      expect(apiAddress('', web: true, page: page), 'https://trade.example.com');
    });

    test('an address built in wins', () {
      expect(apiAddress('https://api.example.com', web: true, page: page), 'https://api.example.com');
    });

    test('a website opened over plain http from another computer is refused', () {
      expect(() => parseApiUrl(apiAddress('', web: true, page: Uri.parse('http://192.168.0.5:8000/'))), throwsA(isA<ApiUrlError>()));
    });

    test('outside a website there is no guess', () {
      expect(apiAddress('', web: false, page: page), '');
    });
  });

  testWidgets('on a computer screen the page stays one narrow column in the middle', (t) async {
    await start(t, token: null);
    t.view.physicalSize = const Size(1600, 900);
    await t.pumpAndSettle();
    final button = t.getRect(key('login-button'));
    expect(button.width, lessThanOrEqualTo(600));
    expect((button.center.dx - 800).abs(), lessThan(1));
  });
}
