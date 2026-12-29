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

The task list, the order, what each task needs and when it is done are in `docs/AGENT_TASKS.md`. The state of each task is in GitHub (the pull requests). They are not copied here.

## How we work together

- The wait points, the workflow for one task and the rules are in `AGENTS.md`, `CONTRIBUTING.md` and `docs/AGENT_TASKS.md`. Read them there.
- Only Ishfaq merges. Raian reviews Ishfaq's pull requests.
- If a task needs a change in `docs/API.md`, stop and ask Ishfaq. Nobody edits it alone.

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

Suggestions, and what was decided (by Ishfaq, 2026-12-28):

1. **Login lock.** Decided: failed logins are counted per address (pull request #7).
2. **Log out.** Decided: logout will also cancel the token on the server (P2).
3. **Browser build.** Decided: the web build is left out until we know the client's phone (P3).
4. **Paging.** Open: `/v1/orders` and `/v1/news` have no paging. Fine for now, but the contract should say so.

Not checked: Flutter packages and versions (P3 must read the current docs and pin exact versions), and PostgreSQL 18 behaviour on Windows (P5).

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
- **Logout, a token needs its own id.** A token is only a signed note, so the server cannot "take it back". On logout the server writes the token's own id (`jti`) on a list of cancelled ids, and refuses any token whose id is on it. Every token gets a random id, because two logins in the same second would otherwise give the same token and one logout would end both phones. An id stays on the list only until its token would have expired anyway. The list is in memory, so a server restart forgets it and a cancelled token works again until it expires. P5 must move the list to the database.
