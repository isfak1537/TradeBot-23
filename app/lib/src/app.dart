import 'dart:async';

import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'links.dart';
import 'push.dart';
import 'screens/login_screen.dart';
import 'screens/order_screen.dart';
import 'shell.dart';
import 'session.dart';
import 'strings.dart';
import 'theme.dart';

/// The whole app. It opens Main when a login token is stored, and Login when not.
class TradeBotApp extends StatefulWidget {
  const TradeBotApp({super.key, required this.api, this.now, this.linkOpener = openInBrowser, this.push = const NoPush()});

  final ApiClient api;
  final DateTime Function()? now;
  final LinkOpener linkOpener;
  final Push push;

  @override
  State<TradeBotApp> createState() => _TradeBotAppState();
}

enum _Stage { starting, loggedOut, loggedIn }

class _TradeBotAppState extends State<TradeBotApp> with WidgetsBindingObserver {
  final _navigator = GlobalKey<NavigatorState>();
  final _messenger = GlobalKey<ScaffoldMessengerState>();
  _Stage _stage = _Stage.starting;
  bool _expired = false;
  late final Session _session = Session(api: widget.api, now: widget.now ?? DateTime.now, onExpired: _expire, linkOpener: widget.linkOpener);

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _ids = widget.push.ids.listen(_sendId);
    _taps = widget.push.taps.listen((tap) {
      _pending = tap;
      _openPending();
    });
    _arrived = widget.push.arrived.listen(_showArrived);
    _start();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _ids.cancel();
    _taps.cancel();
    _arrived.cancel();
    super.dispose();
  }

  /// The phone may keep the app in the background for hours, and the client leaves on purpose to place the order
  /// at the broker. On coming back, every screen stays where it is: Main and Order ask the server again, Confirm
  /// and Skip keep what was typed.
  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) return;
    if (_stage == _Stage.loggedOut) unawaited(_retryUnregister());
    _retryLogout();
    if (_stage != _Stage.loggedIn) return;
    _session.resumes.value++;
  }

  Future<void> _start() async {
    PushTap? started;
    try {
      started = await widget.push.initialTap();
    } catch (_) {
      started = null; // notifications must never keep the app from opening
    }
    final token = await widget.api.tokens.read();
    if (!mounted) return;
    _retryLogout(); // a logout the server has not heard of does not wait for a login
    _pending ??= started;
    setState(() => _stage = token == null ? _Stage.loggedOut : _Stage.loggedIn);
    if (token != null) {
      _afterLogin();
    } else {
      unawaited(_retryUnregister());
    }
  }

  late final StreamSubscription<String> _ids;
  late final StreamSubscription<PushTap> _taps;
  late final StreamSubscription<String> _arrived;
  PushTap? _pending; // a tap that waits for the login

  /// Once logged in: ask for notifications, and open what a tap asked for.
  void _afterLogin() {
    _enablePush();
    WidgetsBinding.instance.addPostFrameCallback((_) => _openPending());
  }

  Future<void>? _retrying;

  void _retryLogout() {
    final now = widget.now ?? DateTime.now;
    _retrying ??= widget.api.retryLogout(now()).then((phoneStays) {
      if (phoneStays && mounted) setState(() => _stillOn = true);
    }).catchError((Object _) {}).whenComplete(() => _retrying = null);
  }

  Future<void> _enablePush() async {
    try {
      // A retry still on its way may carry this phone's id; registering must come after it.
      await _retrying;
      await widget.api.tokens.setUnregisterPending(false); // logged in again, so an old logout no longer counts
      if (await widget.push.askPermission()) await widget.push.register();
    } catch (_) {
      // No notifications this time; the next start tries again.
    }
  }

  /// Stops notifications after a logout. Without a connection Firebase cannot be told, so it is remembered and tried
  /// again when the app is opened or comes back. An expired login never does this.
  Future<void> _unregister() async {
    try {
      await widget.api.tokens.setUnregisterPending(true);
      await widget.push.unregister();
      await widget.api.tokens.setUnregisterPending(false);
    } catch (_) {
      // Still pending.
    }
  }

  Future<void> _retryUnregister() async {
    try {
      if (await widget.api.tokens.unregisterPending()) await _unregister();
    } catch (_) {
      // Storage not readable now; the next start tries again.
    }
  }

  Future<void> _sendId(String id) async {
    if (_stage != _Stage.loggedIn) return;
    try {
      await widget.api.tokens.setInstallationId(id); // logout sends it
      await widget.api.registerDevice(id);
    } on LoginExpired {
      _expire();
    } catch (_) {
      // The next start sends it again.
    }
  }

  /// A notification while the app is open: show its title and ask the server again, as on coming back.
  void _showArrived(String title) {
    if (_stage != _Stage.loggedIn) return;
    _messenger.currentState?.showSnackBar(SnackBar(content: Text(title)));
    _session.resumes.value++;
  }

  Future<void> _openPending() async {
    final tap = _pending;
    if (tap == null || _stage != _Stage.loggedIn) return;
    _pending = null;
    _navigator.currentState?.popUntil((r) => r.isFirst);
    final id = tap.orderId;
    if (id == null) {
      _session.resumes.value++; // ask the server again
      return;
    }
    try {
      // The order id starts with its market. Without this answer we cannot say whether the money is fake, so we open
      // nothing: Main then shows what is wrong.
      final paper = isPaper(await widget.api.home(), id.split('-').first);
      if (!mounted || _stage != _Stage.loggedIn) return;
      _navigator.currentState?.push(MaterialPageRoute<void>(builder: (_) => OrderScreen(orderId: id, paper: paper)));
    } on LoginExpired {
      _expire();
    } catch (_) {}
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
  bool _offline = false;
  bool _stillOn = false; // the server could not remove this phone

  Future<void> _logout() async {
    if (_loggingOut) return; // a double tap sends one request
    _loggingOut = true;
    _session.loggingOut.value = true;
    final told = await widget.api.logout(); // tells the server, and removes the token from the phone either way
    final waiting = widget.api.lastLogoutOffline && await widget.api.tokens.pendingLogout() != null;
    // This phone stops getting notifications. It must not hold the logout up. An expired login does not do this.
    unawaited(_unregister());
    _loggingOut = false;
    _session.loggingOut.value = false;
    _navigator.currentState?.popUntil((r) => r.isFirst);
    if (mounted) {
      setState(() {
        _expired = false;
        _notTold = !told;
        // Without an id nothing is waiting, and no notification can come to this phone.
        _offline = waiting;
        _stillOn = widget.api.lastLogoutPhoneStays;
        _stage = _Stage.loggedOut;
      });
    }
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'TradeBot-23',
        navigatorKey: _navigator,
        scaffoldMessengerKey: _messenger,
        debugShowCheckedModeBanner: false,
        theme: buildTheme(),
        builder: (context, child) => SessionScope(session: _session, child: child!),
        home: switch (_stage) {
          _Stage.starting => const Scaffold(body: Center(child: CircularProgressIndicator())),
          _Stage.loggedOut => LoginScreen(
              key: ValueKey('login-$_expired-$_notTold-$_offline'),
              notice: _stillOn
                  ? Words.loggedOutStillOn
                  : _expired
                      ? Words.sessionExpired
                      : (_offline ? Words.loggedOutOffline : (_notTold ? Words.loggedOutNotTold : null)),
              onLoggedIn: () => setState(() {
                _expired = false;
                _notTold = false;
                _offline = false;
                _stillOn = false;
                _stage = _Stage.loggedIn;
                _afterLogin();
              }),
            ),
          _Stage.loggedIn => HomeShell(onLogout: _logout),
        },
      );
}
