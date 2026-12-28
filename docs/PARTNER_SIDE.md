# Partner side: server and app (P1 to P7)

Owner: Raian (`raianrunam`). Reviewer and merger: the team lead, Ishfaq (`@isfak1537`).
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

Do one task at a time, each in its own branch and its own pull request. Start the next only after the previous pull request is merged.

| Task | Branch | What | Needs first | Raian must provide | Done when |
| --- | --- | --- | --- | --- | --- |
| P1 | `feat/api-skeleton` | Server, login, fake data. Order fields include `low_balance`, `available`, `one_share_cost` | nothing | nothing | Every path tested with and without a token, expired token, 429, every order state |
| P2 | `feat/api-actions` | Confirm, skip, stop, resume, `safety`, `capital-limit` on fake data | P1 merged | nothing | The 409 and 422 cases in `docs/AGENT_TASKS.md` pass |
| P3 | `feat/app-orders` | App: Login, Main, Order, Confirm, Skip, Done | P2 merged | Flutter installed | One full order on a real phone with fake data |
| P4 | `feat/app-rest` | App: Stop, Shares, Share, News, Result, Safety | P3 merged | nothing | Widget tests for each screen |
| P5 | `feat/api-database` | Server reads the real database | P2 merged **and Ishfaq's L5 merged** | PostgreSQL 18 on this PC | Same tests pass on `FakeStore` and the test database |
| P6 | `feat/push` | Push notifications | P4 and P5 merged | Firebase project, client's phone type | One notification arrives with the app closed |
| P7 | `feat/deploy` | Server machine files and `docs/DEPLOY.md` | P5 merged **and Ishfaq's L10 merged** | VPS and domain | Ishfaq can follow the steps without asking a question |

P1 to P4 need nothing from Ishfaq and use fake data, so they run side by side with his L1 to L10 until P5.

## Where we must wait for each other

| Moment | Who waits | For what |
| --- | --- | --- |
| After any P pull request is opened | Raian | Ishfaq reviews and merges. Only he merges |
| Before P2, P3, P4, P6 | Raian | The previous P pull request merged |
| Before P5 | Raian | L5 merged (stop flag and message outbox). Also `docs/DATA.md`, which L4 writes |
| Before P7 | Raian | L10 merged (schedule, watchdog, backup) |
| When Ishfaq changes `docs/API.md` | Raian | Pull `main`, read `docs/API.md` again, ask what changes for the task in progress |
| When Raian needs a change in `docs/API.md` | Both | Stop and ask Ishfaq. Nobody edits it alone |
| After P6 | Raian has free time | P7 needs L10, so Raian reviews Ishfaq's open pull requests and tests the app |
| Rehearsal (J1) | Both | L10 and P7 merged. Then 5 trading days together |

Ishfaq's own pull requests are reviewed by Raian, and Ishfaq merges them (see `docs/LEAD_SIDE.md`).

## How one task goes (Ishfaq's workflow)

1. Name the task, for example P1. Start a new session in this folder.
2. Pull `main` first, read `docs/API.md` again, and say what changed for this task.
3. The agent shows a short plan: files, packages with exact versions, tests. Raian reads it and says yes.
4. Tests first, then code, then all tests. The agent shows the real output.
5. The agent shows the diff. Raian says yes before any commit.
6. Push the branch, open a pull request with every section filled, wait for the two checks (`test (ubuntu-latest)` and `test (windows-latest)`), give Raian the pull request number and link. Do not merge.
7. If Ishfaq asks for changes, fix them on the same branch. No force-push.

## Rules for the partner side (from `AGENTS.md` and `CONTRIBUTING.md`)

- Never push to `main`, never merge, never approve.
- Do not touch `core/`, `plugins/` or `strategies/`. They belong to the bot.
- No SQL in `server/`. The server reads and writes only through `core/records.py` and writes only what `docs/DATA.md` allows.
- Never open or ask for a password, key, token, `.env`, `.tg` or a Firebase service-account file. Raian types any secret himself.
- Tests never use the internet or a real key.

## Setup status of Raian's PC

| Item | Needed for | Status on 2026-12-28 |
| --- | --- | --- |
| Git, GitHub CLI (logged in as `raianrunam`, write access to the repo) | all | Done |
| Python 3.13, `.venv`, `requirements.txt` | all | Done |
| `config/approvals.json` (copy of `config/approvals.example.json`) | tests | Done. Raian copied it himself, because the repo's own rule stops the agent doing it. All 17 tests pass |
| Flutter | P3 | Not installed. Not needed yet. Run `flutter doctor` first when P3 starts. Flutter is not in winget, so it comes from Google's own install steps |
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

Suggestions to talk over with Ishfaq. They are opinions, not decisions, and none changes `docs/API.md` by itself:

1. **Login lock.** "Five failed logins in 15 minutes give 429" with one user could let a stranger keep the real client locked out. Count failures per address as well, or keep the lock short.
2. **Log out.** The contract has no `/v1/logout`, so logging out only deletes the token on the phone. A stolen token works for up to 8 hours. Decide whether that is acceptable.
3. **Browser build.** P3 creates the app for `web` too. A web build needs CORS settings on the server, and `docs/API.md` says nothing about CORS. Either drop `web` or add a rule.
4. **Paging.** `/v1/orders` and `/v1/news` have no paging. Fine for now, but say so in the contract.

Not checked: Flutter packages and versions (P3 must read the current docs and pin exact versions), and PostgreSQL 18 behaviour on Windows (P5).

## Progress

| Task | Status | Pull request | Notes |
| --- | --- | --- | --- |
| Setup | Done. 17 of 17 tests pass on this PC | - | Working copy on latest `main` (commit 8fed847) |
| This file and `docs/LEAD_SIDE.md` | Waiting for Raian's yes, then pull request | - | |
| P1 | Not started | - | Waiting for Raian to name it. `docs/API.md` already has the new order fields, so P1 builds them |
| P2 to P7 | Not started | - | |

## What happens in the back end (learning notes)

Short notes added as each task is built, so Raian can explain the system. Written in plain words.

- (empty until P1)
