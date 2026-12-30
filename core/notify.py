"""Messages for the client: written to the `messages` table and printed. Nothing is sent from here.

Only the kind `report` holds amounts, and it never goes to a phone."""
import sys
from datetime import time, timedelta, timezone
from zoneinfo import ZoneInfo

from core import holidays, signals

DHAKA = timezone(timedelta(hours=6))  # for a market without an opening time


def local_time(cfg, now):
    """`now` in the market's zone: UTC for a market that trades round the clock, else the named `zone` (with its summer
    time), else that of `opens`, else Dhaka."""
    if cfg.get("round_the_clock"):
        return now.astimezone(timezone.utc)
    if cfg.get("zone"):
        return now.astimezone(ZoneInfo(cfg["zone"]))
    opens = time.fromisoformat(cfg["opens"]) if "opens" in cfg else None
    return now.astimezone(opens.tzinfo if opens else DHAKA)


def show(text):
    """Print. A console that cannot write Bangla must not stop a run."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "ascii"
        print(text.encode(encoding, "replace").decode(encoding))


class Outbox:
    """Writes messages at once, so they belong to the open transaction, and prints them after the save with flush()."""

    def __init__(self, records, cfg, paper, now=None):
        """now is the time written on the messages; without it, the database's clock."""
        self.records, self.market, self.paper, self.now = records, cfg["name"], paper, now
        self.stop_percent = f"{cfg.get('kill_drawdown', 0) * 100:g}"
        self.lines = []

    def title(self, text, paper=None):
        paper = self.paper if paper is None else paper
        return f"{self.market.upper()}{' (নকল টাকা)' if paper else ''}: {text}"

    def add(self, kind, title, body, signal_id=None, printed=None, paper=None):
        title = self.title(title, paper)
        self.records.add_message(self.market, kind, title, body, signal_id, self.now)
        self.lines.append(printed if printed is not None else f"{title}\n{body}")

    def flush(self):
        for line in self.lines:
            show(line)
        self.lines = []

    def report(self, text, title="আজকের রিপোর্ট"):
        self.add("report", title, text, printed=text)

    def new_orders(self, count):
        if count:
            self.add("new_order", "নতুন order", f"{count}টা নতুন order আছে। App খুলে দেখুন।")

    def filled(self, count):
        if count:
            self.add("order_filled", "order পূরণ হয়েছে", f"{count}টা order পূরণ হয়েছে। App খুলে দেখুন।")

    def answer_due(self, count, signal_id):
        self.add("answer_due", "উত্তর বাকি", f"{count}টা order-এর উত্তর দেননি। App-এ জানান কী করলেন।", signal_id)

    def result_due(self, count, signal_id):
        self.add("answer_due", "ফল বাকি", f"{count}টা order দিয়েছেন, কিন্তু ফল জানাননি। App-এ জানান।", signal_id)

    def answer_refused(self, symbol, signal_id):
        self.add("warning", "সতর্কতা", f"{symbol} নিয়ে আপনার উত্তরটি নেওয়া যায়নি। App খুলে ঠিক করুন।", signal_id=signal_id)

    def loss_limit(self, stopped):
        rest = ("আপনি bot থামিয়ে রেখেছেন, তাই bot বেচতে বলবে না। শেয়ার নিজে দেখুন।" if stopped
                else "সব শেয়ার বেচার তালিকায়। App খুলে দেখুন।")
        self.add("loss_limit", "Bot থেমে গেছে", f"ক্ষতি {self.stop_percent}% সীমায় পৌঁছেছে। {rest}")

    def run_failed(self):
        self.add("run_failed", "আজকের হিসাব হয়নি", "Bot আজ কাজ শেষ করতে পারেনি। দলনেতাকে জানান।")

    def broker_unknown(self, symbols):
        self.add("warning", "সতর্কতা", f"একটা order পৌঁছেছে কি না জানা যাচ্ছে না: {', '.join(symbols)}। "
                 "Bot আর কোনো order পাঠাচ্ছে না। Broker-এ দেখুন।")

    def broker_mismatch(self, symbols):
        self.add("warning", "সতর্কতা", f"Broker আর bot-এর হিসাবে এই শেয়ার মিলছে না: {', '.join(symbols)}। "
                 "Bot কোনো order পাঠাচ্ছে না। দলনেতাকে জানান।")

    def broker_unreadable(self):
        self.add("warning", "সতর্কতা", "Broker থেকে তথ্য পড়া যাচ্ছে না। Bot কোনো order পাঠাচ্ছে না; খোলা order পূরণ হতে পারে। "
                 "দলনেতাকে জানান।")

    def cancel_failed(self):
        self.add("warning", "সতর্কতা", "Broker-এ order বাতিল করা যায়নি। Broker-এ দেখুন।")

    def not_connected(self):
        self.add("warning", "সতর্কতা", "Broker-এর সাথে সংযোগ নেই (not connected)। Bot কিছু করছে না। দলনেতাকে জানান।")

    def fill_refused(self, symbol):
        self.add("warning", "সতর্কতা", f"Broker-এর একটি fill হিসাবে নেওয়া যায়নি: {symbol}। দলনেতাকে জানান।")

    def sell_rejected(self, symbol):
        self.add("warning", "সতর্কতা", f"Broker এই শেয়ার বেচার order নেয়নি: {symbol}। শেয়ার এখনো হাতে আছে। দলনেতাকে জানান।")

    def warning(self, symbols, printed):
        """The real book holds shares that this run does not watch. At most once a day for the same shares."""
        body = f"আসল টাকার এই শেয়ার bot দেখছে না: {', '.join(symbols)}। বেচতে বলবে না, নিজে দেখুন।"
        if self.records.sent_today(self.market, "warning", body):
            self.lines.append(printed)
        else:
            self.add("warning", "সতর্কতা", body, printed=printed, paper=False)  # about real money, also in paper


def remind(records, cfg, now):
    """One answer_due message per trade_date for orders still waiting for an answer, and one on every trading day while a
    placed order has no result. Nothing on a closed day. Returns the printed text or None."""
    local = local_time(cfg, now)
    today = local.date().isoformat()
    if today in holidays.closed(cfg):
        return None
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    trading_day = signals.WEEKDAYS[local.weekday()] in cfg.get("trading_days", signals.WEEKDAYS)
    with records.transaction():
        records.lock_reminder(cfg["name"])
        # Signals of an earlier paper book, or from before a restart.
        old = {i for book in ("paper", "real") for i in (records.get_state(cfg["name"], book) or {}).get("ignore", [])}
        box = Outbox(records, cfg, paper=False, now=now)
        for placed, add in ((False, box.answer_due), (True, box.result_due)):
            rows = [r for r in records.unanswered(cfg["name"], today, placed) if r[0] not in old]
            if not rows:
                continue
            if placed:  # its money stays reserved, so this comes back until the result is there
                due = trading_day and not records.reminded_between(cfg["name"], "ফল বাকি", midnight, midnight + timedelta(days=1))
            else:
                due = not records.reminded(cfg["name"], rows[0][1])
            if due:
                box.paper = rows[0][2] == "paper"  # a rehearsal with fake money says so
                add(len(rows), rows[0][0])
    if not box.lines:
        return None
    text = "\n".join(box.lines)
    box.flush()
    return text
