# TradeBot-23 app

The client's phone. It shows what the bot suggests and records the client's answers. It holds no API key, never
changes a loss limit and never turns a market `live`. Text for the client is in Bangla. The server paths are in
`docs/API.md`; the look is in `docs/design/`.

This is task P3: Login, Main, Order, Confirm, Skip, Done. Stop, Shares, News, Result and Safety come in P4.

## Run the tests

Flutter 3.50.4 (stable). Inside this folder (`app/`):

    flutter pub get
    flutter analyze
    flutter test

If `flutter` is not found, use its full path, for example `%USERPROFILE%\develop\flutter\bin\flutter` on Windows.
The tests use a fake server and need no internet.

## Run the app

The server address is given when the app is built, never written in the code. It must be `https`. Plain `http` is
accepted only for `localhost`, `127.0.0.1` and `[::1]` while developing:

    flutter run --dart-define=API_URL=https://your-server.example

Without a valid address the app shows a message and does nothing else.

## Notes

- The login token is the only secret on the phone. It is kept in the phone's secure storage and removed at logout.
- Android: auto-backup is switched off, so a backup never copies the token.
- The font Anek Bangla is bundled in `assets/fonts/` (SIL Open Font License 1.1, see `OFL.txt` there).
