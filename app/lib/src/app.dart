import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'links.dart';
import 'screens/login_screen.dart';
import 'shell.dart';
import 'session.dart';
import 'strings.dart';
import 'theme.dart';

/// The whole app. It opens Main when a login token is stored, and Login when not.
class TradeBotApp extends StatefulWidget {
  const TradeBotApp({super.key, required this.api, this.now, this.linkOpener = openInBrowser});

  final ApiClient api;
  final DateTime Function()? now;
  final LinkOpener linkOpener;

  @override
  State<TradeBotApp> createState() => _TradeBotAppState();
}

enum _Stage { starting, loggedOut, loggedIn }

class _TradeBotAppState extends State<TradeBotApp> with WidgetsBindingObserver {
  final _navigator = GlobalKey<NavigatorState>();
  _Stage _stage = _Stage.starting;
  bool _expired = false;
  late final Session _session = Session(api: widget.api, now: widget.now ?? DateTime.now, onExpired: _expire, linkOpener: widget.linkOpener);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _start();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  /// The client leaves on purpose to place the order at the broker and may be away for hours. On coming back to the
  /// page, every screen stays where it is: Main and Order ask the server again, Confirm and Skip keep what was typed.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _stage == _Stage.loggedIn) _session.resumes.value++;
  }

  Future<void> _start() async {
    final token = await widget.api.tokens.read();
    if (!mounted) return;
    setState(() => _stage = token == null ? _Stage.loggedOut : _Stage.loggedIn);
  }

  /// Any screen calls this when the server says the login is no longer valid.
  void _expire() {
    _navigator.currentState?.popUntil((r) => r.isFirst);
    if (mounted) {
      setState(() {
        _expired = true;
        _stage = _Stage.loggedOut;
      });
    }
  }

  bool _loggingOut = false;
  bool _notTold = false;

  Future<void> _logout() async {
    if (_loggingOut) return; // a double tap sends one request
    _loggingOut = true;
    _session.loggingOut.value = true;
    final told = await widget.api.logout(); // tells the server, and removes the token from the phone either way
    _loggingOut = false;
    _session.loggingOut.value = false;
    _navigator.currentState?.popUntil((r) => r.isFirst);
    if (mounted) {
      setState(() {
        _expired = false;
        _notTold = !told;
        _stage = _Stage.loggedOut;
      });
    }
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'TradeBot-23',
        navigatorKey: _navigator,
        debugShowCheckedModeBanner: false,
        theme: buildTheme(),
        // One column, also on a wide computer screen.
        builder: (context, child) => ColoredBox(
          color: Theme.of(context).scaffoldBackgroundColor,
          child: Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 600), child: SessionScope(session: _session, child: child!))),
        ),
        home: switch (_stage) {
          _Stage.starting => const Scaffold(body: Center(child: CircularProgressIndicator())),
          _Stage.loggedOut => LoginScreen(
              key: ValueKey('login-$_expired-$_notTold'),
              notice: _expired ? Words.sessionExpired : (_notTold ? Words.loggedOutNotTold : null),
              onLoggedIn: () => setState(() {
                _expired = false;
                _notTold = false;
                _stage = _Stage.loggedIn;
              }),
            ),
          _Stage.loggedIn => HomeShell(onLogout: _logout),
        },
      );
}
