# Partner side: server and app (P1 to P7)

Owner: Raian (`raianrunam`). Reviewer: the team lead, Ishfaq (`@isfak1537`).
Source of truth for the tasks: `docs/AGENT_TASKS.md`. Source of truth for the server contract: `docs/API.md`.
This file explains the partner side in plain words and keeps a running record. It does not replace those two files.
Last updated: 2026-12-28.

## What this side builds

The bot (Ishfaq's side) decides and writes its results to a PostgreSQL database. The partner side is the part the client touches:

    bot  ->  PostgreSQL database  ->  FastAPI server  ->  Flutter app  ->  client's phone
                                           ^                                   |
                                           +------ confirm / skip / stop ------+

- **Server (P1, P2, P5):** the only door between the app and the data. It checks the password, shows orders, and records the client's answers. It never changes the book and never holds a broker key.
- **App (P3, P4, P6):** screens in Bangla, plus push notifications. It never holds a key, never changes a loss limit and never turns a market `live`.
- **Server machine (P7):** files and steps to put the server on a VPS. Written only, nothing is connected.

The client places orders in their own broker app. The app only records what they did.

## Tasks in order

The task list, the order, what each task needs and when it is done are in `docs/AGENT_TASKS.md`. The state of each task is in GitHub (the pull requests). They are not copied here.

## How we work together

- The wait points, the workflow for one task and the rules are in `AGENTS.md`, `CONTRIBUTING.md` and `docs/AGENT_TASKS.md`. Read them there.
- Ishfaq merges. Raian may merge his own pull request after Ishfaq approves it. Raian's agent never merges.
- Raian reviews Ishfaq's pull requests.
- If a task needs a change in `docs/API.md`, stop and ask Ishfaq. Nobody edits it alone.

## Setup status of Raian's PC

| Item | Needed for | Status on 2026-12-28 |
| --- | --- | --- |
| Git, GitHub CLI (logged in as `raianrunam`, write access to the repo) | all | Done |
| Python 3.13, `.venv`, `requirements.txt` | all | Done |
| `config/approvals.json` (copy of `config/approvals.example.json`) | tests | Done. Raian copied it himself, because the repo's own rule stops the agent doing it. All 17 tests pass |
| Flutter | P3 | Installed 2026-12-29: Flutter 3.50.4 (stable) in `C:\Users\User\develop\flutter`, from Google's official download, on the user PATH. `flutter doctor` still reports no Android SDK (needed to run on an Android phone) and no Visual Studio (only for Windows desktop apps, which we do not build). Android Studio is not installed yet |
| PostgreSQL 18 | P5 | Not installed. Not needed yet. Available as winget `PostgreSQL.PostgreSQL.18` (18.7). The installer asks for a superuser password, which Raian types himself. Ishfaq's `docs/DATABASE_SETUP.md` (written in L4) says how to create the databases |
| Firebase project | P6 | Not created |
| VPS and domain | P7 | Not bought. Ishfaq and the client decide who pays |

## Questions that need an answer before the task that uses them

- Is the repository allowed to stay public? (the client must agree)
- Android or iPhone for the client? Needed before P6. iPhone push needs an Apple Developer membership, or the app added to the Home Screen as a web app.
- Who pays for Claude API, the VPS and the domain? Needed before L7 and P7.

## Research notes (checked 2026-12-28)

Verified from official or primary pages:

- **Push targets.** Firebase's own migration page says Installation IDs (FIDs) replace registration tokens as messaging targets, the server sends to `fid` and `fids`, and `getToken()` is marked deprecated. So P6's "use the installation id" is right. The client calls `register` and gets the FID through an `onRegistered` callback. Source: firebase.google.com/docs/cloud-messaging/migrate/tokens-to-fids
- **Freqtrade's REST API** (a mature bot) listens on `127.0.0.1` by default, says not to expose it to the internet, wants a random password and a JWT secret of 32 or more characters, and has no HTTPS of its own. Our design (32-byte secret, Argon2, HTTPS through Caddy, closed ports) is at least as strict. Ideas only: Freqtrade is GPL-3.0, so no code is copied. Source: freqtrade.io/en/stable/rest-api/

Suggestions, and what was decided (by Ishfaq, 2026-12-28):

1. **Login lock.** Decided: failed logins are counted per address (pull request #7).
2. **Log out.** Decided: logout will also cancel the token on the server (pull request #15).
3. **Browser build.** Decided: the web build is left out until we know the client's phone (P3).
4. **Paging.** Open: `/v1/orders` and `/v1/news` have no paging. Fine for now, but the contract should say so.

Flutter app (P3), checked 2026-12-29:

- **Packages (pub.dev):** `http` 1.7.0, `flutter_secure_storage` 11.2.0 and `flutter_lints` 6.0.0 fit our Dart 3.14.4. `material_ui` 1.14.0 is the official Material library from the `flutter/packages` repository. In this Flutter, `package:flutter/material.dart` is marked deprecated by the analyzer, so the app uses `material_ui`. All are pinned to exact versions.
- **Secure storage (its README):** Android 6 (API 23) or newer is needed, and Flutter's default minimum is 24. It says to turn off Android auto-backup, which the app does. Its web storage is "experimental, use at your own risk".
- **Font:** Anek Bangla is under the SIL Open Font License 1.1 (Google's font repository), so it may be bundled. It is in `app/assets/fonts/` with its licence.
- **CI action:** `subosito/flutter-action` v2.24.0 (MIT, active), pinned to its commit in `.github/workflows/app.yml`.

App, other screens (P4), checked 2026-12-29:

- **Package (pub.dev):** `url_launcher` 6.3.3, published by flutter.dev from the `flutter/packages` repository, a "Flutter Favorite". Its licence file is a BSD-style licence ("Copyright 2013 The Flutter Authors"). It opens a link in the phone's browser. Android 11 and newer need a `<queries>` entry for `https` in `AndroidManifest.xml` (added). The chart on Result is drawn with Flutter itself, so no chart package.
- **Android tools (installed on this PC):** Android SDK platform 36, build-tools 36.0.0, NDK 28.2.13676358, JDK 17 and an emulator image, in `C:\Users\User\develop\android-sdk`. About 5.8 GB. The command-line `sdkmanager` here names packages with `/` (for example `ndk/28.2.13676358`). `flutter config --android-sdk` and `--jdk-dir` point Flutter at them.

Not checked: the app on a real phone. The P3 screens were run once on an Android 36 emulator against a local test server (login, Main, Order, Confirm, leaving and coming back, Save, Done). The P4 screens were not run on any screen yet: they are checked only by widget tests. The Bangla words were written from memory, with no native review: Raian should read them. There is no web build: Ishfaq left it out until we know the client's phone. PostgreSQL 18 behaviour on Windows (P5) is also not checked.

## What happens in the back end (learning notes)

Short notes added as each task is built, so Raian can explain the system. Written in plain words.

- **P1, login.** The password is never stored. The server keeps only an Argon2 hash and re-hashes what the client types to compare. A right login gets a signed token (HS256, 8 hours) that the app sends on every call. The server checks the signature and the expiry, so it needs no session table.
- **P1, login limit.** Five failed logins in 15 minutes lock that client address. The attempt is counted under a lock before the slow password check, so many requests at once cannot slip past the limit.
- **P1, fake data.** The server talks to a `Store`. For now it is `FakeStore` with invented orders. P5 adds a real store that reads the database, and the paths do not change.
- **P2, answers change the data.** Confirm, skip, stop, resume and the capital limit now write to `FakeStore`. It lives in memory and one lock guards it, so two requests never write at once. Stopping the server forgets everything. P5 puts the same rules on the real database.
- **P2, `filled` replaces.** The client sends the total filled so far, not "how many more". So sending the same call twice is safe, and a part-fill is simply overwritten by the next call.
- **P2, Stop and undo.** Stop turns `waiting` orders into `expired` and remembers which ones. For 30 seconds the client can undo without a password, and exactly those orders come back (never one the client answered meanwhile). After that, resume needs the password and the orders stay expired.
- **P2, one password check.** Login, resume and the capital limit all use the same check and the same per-address failure count. A wrong password on any of them counts toward the five-failure lock, and a right one gives back only its own place.
- **P2, what the server never does.** There is still no path to change the mode, a loss limit or an API key. The capital limit is the only setting the client can change, and only with the password.
- **P3, what the app holds.** Only one secret: the login token, in the phone's secure storage (Keychain on iPhone, encrypted storage on Android). Logout deletes it. The password is sent once at login and is never kept or shown again, and the password box is cleared after a wrong try.
- **P3, a 401 means "log in again".** Any call that gets 401 removes the token and sends the app back to Login with a message. A lost connection does not log the client out: it only says there is no connection.
- **P3, never old data as new.** Every refresh first removes the old orders, then asks the server. If the server cannot be reached, the screen says so and shows no orders. Nothing is saved on the phone.
- **P3, a double tap sends one request.** The button is disabled while a call runs, and the code also refuses a second call. The server treats a repeated confirm as harmless too (P2), so there are three layers.
- **P3, no price or advice is written in the app.** Every amount comes from the server. The one thing the app works out is the total on the Confirm screen, and it uses the fee the server reported for one share (`one_share_cost` divided by `last_close`), so no fee number is in the code. A test scans the source for written amounts.
- **P3, the server address.** It is set when the app is built (`--dart-define=API_URL=...`). It must be https, except localhost while developing. An address with a name or password inside is refused.
- **P3, the app can only send three things:** login, "I placed it" (confirm) and "I did not" (skip). A test checks the code for any other POST, and for a way to send a mode.
- **P3, coming back to the app.** The phone can keep the app paused for hours, and the client leaves on purpose to place the order at the broker. Flutter tells the app when it comes back to the front (the `resumed` event). Every screen then stays where it is: Main and Order ask the server again, Confirm and Skip keep what was typed. Confirm needs no reload, because an order's price and fee do not change, and the server checks the order's state when the client saves. A late answer for an expired order is allowed. Nothing happens while logged out.
- **P3, one answer at a time.** Main numbers each load. If an old, slow answer arrives after a newer one, it is thrown away, so old data can never replace new data.
- **P3, Bangla digits.** A client may type `১২`. The app turns `০-৯` into `0-9` before it checks and sends the number. The server only ever gets normal numbers.
- **P3, news not checked.** The order detail says `news_checked`. A buy order where it is false, or missing, shows "খবর দেখা হয়নি" on the Order and Confirm screens. A missing value counts as not checked: when something is unknown, the safer thing is to say so. A sell never shows it, because news never blocks a sell.
- **Logout, a token needs its own id.** A token is only a signed note, so the server cannot "take it back". On logout the server writes the token's own id (`jti`) on a list of cancelled ids, and refuses any token whose id is on it. Every token gets a random id, because two logins in the same second would otherwise give the same token and one logout would end both phones. An id stays on the list only until its token would have expired anyway. The list is in memory, so a server restart forgets it and a cancelled token works again until it expires. P5 moves the list to the database as `docs/DATA.md` says: table `revoked_tokens`, the SHA-256 hash of the token (not the token). That works because every token now has its own id, so no two logins share a token and a hash.
- **P4, four tabs.** Today, Shares, Result and Safety, as in the design. A tab asks the server again every time it opens, so it never shows data from an earlier visit. The Stop button is on every tab.
- **P4, a wrong password is not an expired login.** The server answers 401 with the same text in both cases. If the app treated every 401 as "log in again", one wrong password on Resume would log the client out. So after a 401 on a call that carries the password, the app asks a harmless question (`/v1/home`) with the token. If that works, the token is good and the password was wrong. If it also gives 401, the login really ended. A suggestion for Ishfaq: a separate error code would be simpler (open).
- **P4, Stop and undo.** Stop asks first, says that nothing is sold, then sends `stop` for `all`. Every market is in one of three states and is listed once: running (Stop is offered, even when another market is halted), stopped by the client (30 second undo, then the password) or halted by the loss limit (password only; a market that is both counts as halted, because undo works for stopped only). For 30 seconds the app offers undo, which is a resume with no password. The app does not trust its own clock to be right: it always asks the server, and the server says if the time is over. After the 30 seconds the real server answers a resume with no password with **422 `invalid`**, not 401, so the app reads 422 as "undo time is over" and not as a server error. The undo button also hides itself when the time passes. (My first fake server answered 401, so the first test passed while the real server would have shown a wrong message: a fake must copy the real server, and `server/app.py` is where to check.) When the Stop screen closes, the tab underneath asks the server again, so cancelled orders are not shown as waiting. Resume needs the password and is sent for one market at a time, because the contract has no `all` for resume.
- **P4, old data must never look new.** Today, Shares, a Share and Result all show when the bot last ran (`last_run.finished_at`) and a warning when a run failed, as `docs/API.md` asks. A share's `last_close` is the last closing price, so the Share screen says "last closing price", not "price now". The halted view shows the fake-money banner in paper mode. Not checked: the Bangla words for these (from memory).
- **P4, halted.** When the bot stopped itself at the loss limit, the screen says so, shows today's value and the stop value from the server, and says the limit starts again from today. The numbers come from the server. The contract has no field for "how much was lost".
- **P4, the capital limit takes two steps.** Type the amount and the password, then read old and new and say yes once more. Nothing is sent before that second yes. The password stays only in that screen, is cleared after the call, and is never saved.
- **P4, links.** News links come from outside, so the app opens one only when it is a plain `https` address with no name or password inside. Anything else (for example `javascript:` or `http:`) is not offered as a link at all.
- **P4, Claude's opinion.** It is shown with the label "Claude-এর মত, ভুল হতে পারে" and never changes a button or an order. The app has no code that reads it for anything except showing it.
- **P4, what the design has but the contract does not.** The "bot holds at most 10" line, the sell line on a share's price chart, "buy and hold" on Result, a profit percentage, and a whole-market Claude opinion on News. They are left out until `docs/API.md` has a field for them.

- **Skip on a filled order, and a blocked order that was bought anyway.** The lead changed two rules in `docs/API.md`. (1) `skip` on a `filled` order now means "I did not buy or sell": the order becomes `skipped`, nothing is filled (`filled_qty` 0, no price), and the bot takes the earlier answer out of its books. (2) A news block stops the client from *placing* an order, but a client who bought the share anyway can still report it `filled`, so the bot's books match the real shares. Only `placed` on a blocked order is refused. `FakeStore` and the app follow both. In the app, a filled order shows what was answered and one button, "I did not actually buy" or "I did not actually sell". It asks once, and only the second yes sends the request. The app does not offer "I bought a blocked share anyway" yet: the contract allows it, but the design has no such button, so the lead decides. In `orders` a row with quantity 0 is a cancelled answer and must not be counted as a trade (P5 must do this in the results). Not checked: the Bangla words for the new button and question (from memory), and the app on a phone. The first version of the button could not be reached: Main loaded waiting orders only, and a filled order leaves that list, so my tests passed through a list that was out of date (found in review). Main now also asks for `filled` orders (the client's own, newest 10) and shows them under "answered orders"; the question box no longer closes when the client taps outside it. The lesson: a test must start from a fresh load, the way the client does.
- **P5 prepare, functions for the server in `core/records.py`.** The server may not write SQL, so everything it needs from the database is a function in `core/records.py` (a small separate pull request, as the lead decided). They sit in their own section at the end: the newest `daily` run, the decision, the newest Claude opinion, the news and the latest skip reason of an order, saving an answer, registering a phone, and cancelling a login token. Three points are worth knowing. (1) **Saving an answer** locks the order's row first. The bot may expire a waiting order at the very moment the client answers; with the lock, the answer sees the order as it really is, and an order is never both answered and expired. The answer and the change of the order are saved in one transaction. (2) **A cancelled token** is saved only as its SHA-256 hash, so the database never holds a token that could be used. (3) **Rights are checked for real.** The tests connect as the database user `tradebot_server`, not as the owner. That is how the first problem showed up: the old `set_capital_limit` also wrote the column `set_by`, which the server may not write, so the client's limit would have failed. For the client it now inserts only `market` and `max_capital`, and the database writes `client` itself. Not checked: the server code that calls these functions (that is P5), and a run on a PostgreSQL other than 18.7 on Windows.
- **Logout in the app.** The Logout button sends `POST /v1/logout` with the token and no body, then deletes the token from the phone. The token is deleted whatever the server answers, so a client can always leave, even with no signal. If the server was not told (no connection, 5 seconds with no answer, or a 5xx), the Login screen says so in one line, because then the old token still works until it expires (about the length set in the server settings). A 401 counts as told: the server already refuses that token. A double tap sends one request. While it waits the Logout button is switched off and shows a small spinner, so the client sees something is happening and cannot tap twice. The 5 seconds are one limit for the whole call: the first version put the limit on the answer and again on its body, so it could wait up to 10 seconds. Not checked: the Bangla note wording (written from memory), a real phone, a real logout against the running server from the app.
- **P5, the server on the real database.** `TRADEBOT_DATA=real` swaps the `FakeStore` for a `RealStore`. It has no SQL: it calls the same functions in `core/records.py` that the bot uses, so the bot and the app cannot disagree. It connects as the database user `tradebot_server` only (the server refuses to start with another user), opens one connection per request and closes it. If the database is down, the app gets a plain 500 and the message never shows the address or password. Logout is now kept in the table `revoked_tokens` as a SHA-256 hash, so a restart does not bring a logged-out token back. The proof that the two stores agree: the whole `FakeStore` test file runs again on a test database filled with the same invented data (`tests/test_real_parity.py`). Differences are chosen, not accidental: a market the bot never ran is left off Home, gives 404 on Result and on the capital limit, and gives the "before the first run" Safety answer. Found by a test: a NUL byte in an order id made PostgreSQL fail and the server answer 500; such text now matches nothing (404). Not checked: a run against a database that holds real bot output, a sell correction in a book that counts the client's answers, and the app on a phone. After the lead's review: Result's curve and biggest fall now start at `since` too (the first version cut only the orders, so an old paper book's fall showed up in the new one); trades and wins come from `orders.ret`, the return the bot itself wrote, instead of a second rule in the server (`records.sale_returns`); and a NUL byte in a device id gives 422, not 500. The lesson: when the bot already stores a number, read it, do not work it out again.
- **Crypto in the app.** A coin is not a share. A quantity may have up to 6 decimals, a cheap coin's price needs more than 2, and for `binance` the server's `one_share_cost` is the smallest order, not the price of one coin. The first app treated it as one coin's price, so amounts on Main and Order would have been badly wrong. Now a coin amount is quantity times price, marked "fee not included" (the contract gives the app no coin fee), and the confirm screen has no plus and minus for coins. The lesson: the same field name can mean something else in another market, so read the contract per market. Checked with invented data only, not on a phone.
- **P7, the server machine.** The API server listens only to its own machine (`127.0.0.1`). Caddy is the one door from outside: it holds the HTTPS certificate and passes each request inside. So every request reaches the server "from 127.0.0.1", and Caddy writes the real address into the header `X-Forwarded-For`. A header is only text, and anyone can send one, so two rules matter: Caddy throws away what a stranger sent and writes its own (its documentation), and uvicorn believes the header only when it comes from `127.0.0.1` (read in the installed uvicorn 0.58.0, and tested). Without the header every client would look like one address, and five wrong logins by a stranger would lock the real client out. One home or phone usually gets a whole IPv6 /64 (very many addresses), so the login limit counts the /64 as one. The API server has its own Linux account with only the server's database password, and cannot change its own code. The steps are in [DEPLOY.md](DEPLOY.md). Not run on a real server.
