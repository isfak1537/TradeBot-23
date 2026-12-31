# TradeBot-23 website

What the client opens on a computer or a phone browser. It shows what the bot suggests and records the client's answers. It holds no API key, never
changes a loss limit and never turns a market `live`. Text for the client is in Bangla. The server paths are in
`docs/API.md`; the look is in `docs/design/`.

## Run the tests

Flutter 3.50.4 (stable). Inside this folder (`app/`):

    flutter pub get
    flutter analyze
    flutter test

If `flutter` is not found, use its full path, for example `%USERPROFILE%\develop\flutter\bin\flutter` on Windows.
The tests use a fake server and need no internet.

## Run it on your own computer

Build the website, then let the server serve it. Inside `app/`:

    flutter build web --release --no-web-resources-cdn

Then set `WEB_DIR` to the full path of `app/build/web` next to the server's other settings (see the main `README.md`), start the server and open `http://localhost:8000`.

To build a website that talks to a server somewhere else, add `--dart-define=API_URL=https://your-server.example`. The address must be `https`; plain `http` is accepted only for `localhost`, `127.0.0.1` and `[::1]`.

## Notes

- There are no notifications (ADR 0015). Open the page to see new orders.
- The login token is the only secret in the browser. It is kept in local storage, encrypted by `flutter_secure_storage`, and removed at logout. This is weaker than a phone's secure storage.
- The font Anek Bangla is bundled in `assets/fonts/` (SIL Open Font License 1.1, see `OFL.txt` there).
