"""Messages for the client: written to the `messages` table and printed. Nothing is sent from here.

Only the kind `report` holds amounts, and it never goes to a phone."""
import sys
from datetime import time, timedelta, timezone

DHAKA = timezone(timedelta(hours=6))  # for a market without an opening time


def show(text):
    """Print. A console that cannot write Bangla must not stop a run."""
    try:
        print(text)
    except UnicodeEncodeError:
        encoding = sys.stdout.encoding or "ascii"
        print(text.encode(encoding, "replace").decode(encoding))


class Outbox:
    """Writes messages at once, so they belong to the open transaction, and prints them after the save with flush()."""

    def __init__(self, records, cfg, paper):
        self.records, self.market, self.paper = records, cfg["name"], paper
        self.stop_percent = f"{cfg.get('kill_drawdown', 0) * 100:g}"
        self.lines = []

    def title(self, text, paper=None):
        paper = self.paper if paper is None else paper
        return f"{self.market.upper()}{' (নকল টাকা)' if paper else ''}: {text}"

    def add(self, kind, title, body, signal_id=None, printed=None, paper=None):
        title = self.title(title, paper)
        self.records.add_message(self.market, kind, title, body, signal_id)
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
    """One answer_due message per trade_date for orders still waiting for an answer. Returns the printed text or None."""
    opens = time.fromisoformat(cfg["opens"]) if "opens" in cfg else None
    today = now.astimezone(opens.tzinfo if opens else DHAKA).date().isoformat()
    with records.transaction():
        records.lock_reminder(cfg["name"])
        waiting = records.unanswered(cfg["name"], today)
        if not waiting or records.reminded(cfg["name"], waiting[0][1]):
            return None
        box = Outbox(records, cfg, paper=False)  # only alert asks for answers
        box.answer_due(len(waiting), waiting[0][0])
    text = "\n".join(box.lines)
    box.flush()
    return text
