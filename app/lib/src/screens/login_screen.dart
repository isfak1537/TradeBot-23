import 'package:material_ui/material_ui.dart';

import '../api.dart';
import '../session.dart';
import '../strings.dart';
import '../theme.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.onLoggedIn, this.notice});

  final VoidCallback onLoggedIn;
  final String? notice;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _user = TextEditingController();
  final _password = TextEditingController();
  bool _busy = false;
  String? _message;

  @override
  void initState() {
    super.initState();
    _message = widget.notice;
  }

  /// A notice can arrive while the screen is open. What the client has typed stays.
  @override
  void didUpdateWidget(LoginScreen old) {
    super.didUpdateWidget(old);
    if (widget.notice != old.notice) _message = widget.notice;
  }

  @override
  void dispose() {
    _user.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy) return; // a double tap sends one request
    if (_user.text.trim().isEmpty || _password.text.isEmpty) {
      setState(() => _message = Words.fillBoth);
      return;
    }
    setState(() {
      _busy = true;
      _message = null;
    });
    final api = SessionScope.of(context).api;
    String? failure;
    try {
      await api.login(_user.text.trim(), _password.text);
    } on WrongLogin {
      failure = Words.wrongLogin;
    } on TooManyAttempts {
      failure = Words.tooManyAttempts;
    } on NoConnection {
      failure = Words.noConnection;
    } on ApiException {
      failure = Words.serverProblem;
    }
    if (!mounted) return;
    if (failure == null) {
      widget.onLoggedIn();
      return;
    }
    _password.clear(); // a wrong password is never left on the screen
    setState(() {
      _busy = false;
      _message = failure;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: SingleChildScrollView(padding: const EdgeInsets.fromLTRB(20, 48, 20, 24), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const Text(Words.loginTitle, style: TextStyle(fontSize: 34, fontWeight: FontWeight.w700)),
            const SizedBox(height: 28),
            TextField(
              key: const Key('username'),
              controller: _user,
              enabled: !_busy,
              autocorrect: false,
              enableSuggestions: false,
              textInputAction: TextInputAction.next,
              autofillHints: const [AutofillHints.username],
              decoration: const InputDecoration(labelText: Words.username, filled: true, fillColor: Palette.white, border: OutlineInputBorder(borderSide: BorderSide.none)),
            ),
            const SizedBox(height: 16),
            TextField(
              key: const Key('password'),
              controller: _password,
              enabled: !_busy,
              obscureText: true,
              autocorrect: false,
              enableSuggestions: false,
              onSubmitted: (_) => _submit(),
              autofillHints: const [AutofillHints.password],
              decoration: const InputDecoration(labelText: Words.password, filled: true, fillColor: Palette.white, border: OutlineInputBorder(borderSide: BorderSide.none)),
            ),
            if (_message != null) ...[
              const SizedBox(height: 16),
              Text(_message!, key: const Key('login-message'), style: const TextStyle(fontSize: 17, color: Palette.danger)),
            ],
            const SizedBox(height: 24),
            FilledButton(key: const Key('login-button'), onPressed: _busy ? null : _submit, child: const Text(Words.loginButton)),
          ])),
        ),
      );
}
