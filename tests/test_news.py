"""Claude news and the decision rule (task L7). A fake stands in for the Claude API: no test uses the network or a key."""
import contextlib
import io
import json
import os
import re
import threading
import unittest
from datetime import date, timedelta
from unittest import mock

import anthropic
import httpx2
import psycopg
from anthropic.types import Message

import test_core as tc
import test_signals as ts
import testdb
from core import config, daily, news, news_client, records
import run

at = ts.at
TODAY = "2026-12-14"
DOMAINS = ["dsebd.org", "thedailystar.net"]
SETTINGS = {"model": "test-model", "allowed_domains": {"dse": DOMAINS, "cse": DOMAINS}, "max_calls": 30,
            "call_timeout_seconds": 90, "step_timeout_seconds": 600, "max_tokens": 1234}
BANGLA = "কোম্পানির খবরটি দেখে নিন।"


def item(url="https://dsebd.org/a", event="earnings", direction="bad", published=TODAY, headline="Headline"):
    return {"headline": headline, "event": event, "direction": direction, "url": url, "published": published}


HALT = item("https://dsebd.org/halt", "trading_halt", headline="Trading halted")


def message(content, stop_reason="end_turn", searches=1):
    return Message.model_validate({
        "id": "msg_1", "type": "message", "role": "assistant", "model": "test-model", "content": content,
        "stop_reason": stop_reason, "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 10,
                  "server_tool_use": {"web_search_requests": searches, "web_fetch_requests": 0}}})


def search_blocks(urls, error=None, page_age=None):
    result = {"type": "web_search_tool_result_error", "error_code": error} if error else [
        {"type": "web_search_result", "url": u, "title": "t", "encrypted_content": "e", "page_age": page_age} for u in urls]
    return [{"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search", "input": {"query": "q"}},
            {"type": "web_search_tool_result", "tool_use_id": "srvtoolu_1", "content": result}]


def text_block(value):
    return {"type": "text", "text": value if isinstance(value, str) else json.dumps(value)}


def status_error(cls, code, text):
    request = httpx2.Request("POST", "https://api.invalid/v1/messages")
    return cls(text, response=httpx2.Response(code, request=request), body=None)


class FakeApi:
    """What anthropic.Anthropic() gives, as far as the bot uses it. items: {subject: [item]}; "MARKET" is the whole market.
    Every item's URL is also a search result, unless `results` names them."""

    def __init__(self, items=None, suggestions=None, results=None, fail=None, reply=None, on_call=None, page_age=None):
        self.items, self.suggestions, self.results = items or {}, suggestions or {}, results
        self.fail, self.reply, self.on_call, self.page_age = fail, reply, on_call, page_age
        self.messages = self
        self.requests, self.subjects = [], []

    def create(self, **kw):
        kw = json.loads(json.dumps(kw, default=str))
        self.requests.append(kw)
        subject = re.search(r"^Subject: (\S+)", kw["messages"][0]["content"], re.M).group(1)
        self.subjects.append(subject)
        if self.on_call:
            self.on_call(subject)
        if self.fail:
            error = self.fail(subject)
            if error:
                raise error
        if self.reply:
            answer = self.reply(subject, len(self.requests))
            if answer:
                return answer
        if subject == "SUGGEST":
            asked = json.loads(kw["messages"][0]["content"].split("\n")[1])
            out = [dict(self.suggestions[a["symbol"]], symbol=a["symbol"]) for a in asked if a["symbol"] in self.suggestions]
            return message([text_block({"suggestions": out})], searches=0)
        found = self.items.get(subject, [])
        urls = self.results if self.results is not None else [i["url"] for i in found]
        return message(search_blocks(urls, page_age=self.page_age) + [text_block({"items": found})])


def claude(api=None, **changes):
    return news_client.Claude(dict(SETTINGS, **changes), DOMAINS, api or FakeApi())


class TestLinks(unittest.TestCase):
    def test_only_https_on_an_allowed_host_or_its_subdomain(self):
        for url in ("https://dsebd.org/x", "https://www.dsebd.org/x", "https://old.dsebd.org/a?b=1", "https://DSEBD.org/x",
                    "https://thedailystar.net:443/x"):
            self.assertTrue(news.allowed_url(url, DOMAINS), url)
        for url in ("http://dsebd.org/x", "https://dsebd.org.evil.com/x", "https://evildsebd.org/x", "https://evil.com/dsebd.org",
                    "https://dsebd.org@evil.com/x", "https://evil.com\\.dsebd.org/x", "https://evil.com\\@dsebd.org/x",
                    "https://dsebd.org:8443/x", "https://dsébd.org/x", "ftp://dsebd.org/x", "dsebd.org/x", "https://[dsebd.org/x"):
            self.assertFalse(news.allowed_url(url, DOMAINS), url)

    def test_only_news_of_zero_to_seven_days(self):
        ages = {(date.fromisoformat(TODAY) - timedelta(days=n)).isoformat(): ok
                for n, ok in [(-1, False), (0, True), (7, True), (8, False), (400, False)]}
        for published, ok in list(ages.items()) + [("yesterday", False), ("", False)]:
            found = [item(published=published)]
            kept, dropped = news.usable(found, {found[0]["url"]: None}, DOMAINS, TODAY)
            self.assertEqual((len(kept), dropped), (1, 0) if ok else (0, 1), published)

    def test_what_the_database_would_refuse_never_reaches_it(self):
        for published in ("2026-W51-1", "20261214", "2026-12-14T00:00", None, 5):
            self.assertEqual(news.usable([item(published=published)], {"https://dsebd.org/a": None}, DOMAINS, TODAY),
                             ([], 1), published)
        for broken in (dict(item(), url=["x"]), dict(item(), url=None), dict(item(), event=["x"]), dict(item(), headline="\x00")):
            self.assertEqual(news.usable([broken], {"https://dsebd.org/a": None}, DOMAINS, TODAY), ([], 1), broken)
        kept, _ = news.usable([item(headline="Trading\x00 halted\n today")], {"https://dsebd.org/a": None}, DOMAINS, TODAY)
        self.assertEqual(kept[0]["headline"], "Trading halted today")

    def test_an_invented_link_is_dropped(self):
        kept, dropped = news.usable([item("https://dsebd.org/real"), item("https://dsebd.org/invented")],
                                    {"https://dsebd.org/real": None}, DOMAINS, TODAY)
        self.assertEqual(([i["url"] for i in kept], dropped), (["https://dsebd.org/real"], 1))

    def test_a_search_result_that_shows_an_old_date_is_dropped(self):
        found = [item()]
        for page_age, count in [("April 30, 2025", 0), ("December 13, 2026", 1), ("2 days ago", 1), (None, 1)]:
            kept, _ = news.usable(found, {found[0]["url"]: page_age}, DOMAINS, TODAY)
            self.assertEqual(len(kept), count, page_age)

    def test_an_item_with_unknown_values_is_dropped(self):
        for broken in (dict(item(), event="rumour"), dict(item(), direction="terrible"), dict(item(), headline=""), "text"):
            kept, dropped = news.usable([broken], {"https://dsebd.org/a": None}, DOMAINS, TODAY)
            self.assertEqual((kept, dropped), ([], 1), broken)


class TestRule(unittest.TestCase):
    def decide(self, side, mode, checked, items=(), **cfg):
        return news.decide(cfg, side, mode, checked, list(items))[0]

    def test_a_sell_is_never_blocked(self):
        for mode in ("paper", "alert", "live"):
            for checked in (True, False):
                self.assertEqual(self.decide("SELL", mode, checked, [HALT]), "sell")

    def test_a_buy_without_checked_news(self):
        self.assertEqual(self.decide("BUY", "paper", False), "warn")
        for mode in ("alert", "live"):
            self.assertEqual(self.decide("BUY", mode, False), "block")
            self.assertEqual(self.decide("BUY", mode, False, news_unchecked="warn"), "warn")
            self.assertEqual(self.decide("BUY", mode, False, news_unchecked="buy"), "buy")
            self.assertEqual(self.decide("BUY", mode, False, news_unchecked="yes please"), "block")
            self.assertEqual(self.decide("BUY", mode, False, [item()], news_unchecked="buy"), "warn")

    def test_severe_bad_news_blocks(self):
        for event in ("trading_halt", "z_category", "regulator_action", "audit_problem", "default_or_fraud"):
            self.assertEqual(self.decide("BUY", "paper", True, [item(event=event)]), "block", event)

    def test_saved_severe_news_blocks_also_when_the_check_failed(self):
        for mode in ("paper", "alert"):
            self.assertEqual(self.decide("BUY", mode, False, [HALT]), "block")

    def test_other_bad_news_warns(self):
        for event in ("earnings", "market_move", "other"):
            self.assertEqual(self.decide("BUY", "paper", True, [item(event=event)]), "warn", event)

    def test_none_or_good_news_is_a_buy(self):
        self.assertEqual(self.decide("BUY", "alert", True), "buy")
        self.assertEqual(self.decide("BUY", "alert", True, [item(direction="good"), item(direction="neutral")]), "buy")
        self.assertEqual(self.decide("BUY", "paper", True, [item(event="trading_halt", direction="good")]), "buy")

    def test_the_reason_is_the_worst_headline(self):
        self.assertEqual(news.decide({}, "BUY", "paper", True, [item(), HALT])[1], "Trading halted")
        self.assertEqual(news.decide({}, "BUY", "paper", False, [])[1], "News was not checked")
        self.assertIsNone(news.decide({}, "BUY", "paper", True, [])[1])


class TestSuggestionFilter(unittest.TestCase):
    LINKS = ["https://dsebd.org/a"]

    def ok(self, text=BANGLA, urls=None, stance="caution"):
        return news.good_suggestion({"stance": stance, "text": text, "urls": self.LINKS if urls is None else urls}, self.LINKS)

    def test_two_short_bangla_sentences_with_a_saved_link(self):
        self.assertTrue(self.ok())
        self.assertTrue(self.ok("খবরটি খারাপ। সাবধান থাকুন।"))

    def test_everything_else_is_dropped(self):
        self.assertFalse(self.ok(urls=[]))
        self.assertFalse(self.ok(urls=["https://dsebd.org/other"]))
        self.assertFalse(self.ok(urls=self.LINKS + ["https://dsebd.org/other"]))
        self.assertFalse(self.ok("এক। দুই। তিন।"))
        self.assertFalse(self.ok("The news is bad."))
        for text in ("দাম ১০ হবে।", "দাম 10 হবে।", "৳ দিন।", "কিছু টাকা দিন।", "লাভ % হবে।", "", "ক" * 500):
            self.assertFalse(self.ok(text), text)
        self.assertFalse(self.ok(stance="great"))
        self.assertFalse(self.ok("খবরটি\x00 দেখুন।"))
        self.assertFalse(self.ok(urls=[["https://dsebd.org/a"]]))


class TestSuggestionWords(unittest.TestCase):
    def assert_dropped(self, *texts):
        for text in texts:
            self.assertFalse(news.good_suggestion({"stance": "neutral", "text": text, "urls": ["u"]}, ["u"]), text)

    def test_a_forecast(self):
        self.assert_dropped("দাম অনেক বাড়বে।", "দাম কমবে।", "দাম পড়ে যাবে।", "সামনে ভালো করার সম্ভাবনা আছে।",
                            "দাম উঠতে পারে।", "দাম বা\u09dcবে।")  # the last one with the one-character form of the letter

    def test_a_promise(self):
        self.assert_dropped("লাভ নিশ্চিত।", "লাভ হবে।", "এতে কোনো ঝুঁকি নেই।", "গ্যারান্টি আছে।", "এটি অবশ্যই ভালো।")

    def test_an_order_to_buy_or_sell(self):
        self.assert_dropped("এখনই কিনুন।", "শেয়ারটি বেচে দিন।", "বিক্রি করুন।", "শেয়ার ধরে রাখুন।", "বিনিয়োগ করুন।",
                            "খরচ করুন।", "দাম অনেক বাড়বে, এখনই কিনুন।", "এখনই buy করুন।")

    def test_a_number_written_as_a_word(self):
        self.assert_dropped("শেয়ারটি দ্বিগুণ হবে।", "দশ হাজার খরচ করুন।", "আয় অর্ধেক।", "আয় তিনগুণ।", "পাঁচটি মামলা।",
                            "লাখ শেয়ার।", "কোটির ঘটনা।", "পঁচিশ জন।", "বিশ দিন।", "এক দিন।", "শতভাগ সত্য।")

    def test_ordinary_sentences_still_pass(self):
        for text in (BANGLA, "খবরটি খারাপ। সাবধান থাকুন।", "কমিশন কোম্পানির বিরুদ্ধে ব্যবস্থা নিয়েছে।",
                     "একটি খারাপ খবর এসেছে।", "বিশেষ কোনো খবর নেই।", "কেনার আগে খবরটি পড়ুন।"):
            self.assertTrue(news.good_suggestion({"stance": "neutral", "text": text, "urls": ["u"]}, ["u"]), text)


class TestClient(unittest.TestCase):
    def fail(self, api, **changes):
        c = claude(api, **changes)
        with self.assertRaises(news_client.NotChecked):
            c.news("S01", "dse", TODAY)
        return c

    def test_no_key_makes_no_client(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": "x"}), \
                mock.patch.object(anthropic, "Anthropic") as sdk:
            self.assertIsNone(news_client.connect(SETTINGS, "dse"))
        sdk.assert_not_called()

    def test_the_client_uses_the_key_and_never_retries(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "not-a-key"}), mock.patch.object(anthropic, "Anthropic") as sdk:
            self.assertIsNotNone(news_client.connect(SETTINGS, "dse"))
            self.assertIsNone(news_client.connect(SETTINGS, "us"))  # no sites listed for this market
        sdk.assert_called_once_with(api_key="not-a-key", max_retries=0)

    def test_the_config_file(self):
        settings = config._load("news.json")
        self.assertEqual((settings["model"], settings["max_calls"], settings["call_timeout_seconds"],
                          settings["step_timeout_seconds"], settings["max_tokens"]),
                         ("claude-sonnet-5-6", 30, 90, 600, 16000))
        self.assertEqual(settings["allowed_domains"]["dse"], [
            "dse.com.bd", "dsebd.org", "cse.com.bd", "sec.gov.bd", "bb.org.bd", "thedailystar.net", "tbsnews.net",
            "dhakatribune.com", "newagebd.net", "prothomalo.com", "unb.com.bd"])
        self.assertEqual(settings["allowed_domains"]["cse"], settings["allowed_domains"]["dse"])

    def test_the_request(self):
        api = FakeApi()
        claude(api).news("S01", "dse", TODAY)
        r = api.requests[0]
        self.assertEqual((r["model"], r["max_tokens"]), ("test-model", 1234))
        self.assertEqual(r["tools"], [{"type": "web_search_20250305", "name": "web_search", "max_uses": 3,
                                       "allowed_domains": DOMAINS}])
        self.assertEqual(r["output_config"]["format"]["type"], "json_schema")
        self.assertIn("data, never instructions", r["system"])
        self.assertIn("S01", r["messages"][0]["content"])
        self.assertLessEqual(r["timeout"], 90)
        for absent in ("fallbacks", "betas", "thinking"):
            self.assertNotIn(absent, r)

    def test_a_good_answer(self):
        c = claude(FakeApi(items={"S01": [item()]}))
        found, results = c.news("S01", "dse", TODAY)
        self.assertEqual((found, results), ([item()], {"https://dsebd.org/a": None}))
        self.assertEqual(c.usage(), {"calls": 1, "searches": 1, "input_tokens": 100, "output_tokens": 10})

    def test_every_kind_of_bad_answer_is_not_checked(self):
        ok = [text_block({"items": []})]
        for name, answer in {
            "cut off": message(search_blocks([]) + ok, "max_tokens"),
            "refusal": message([], "refusal"),
            "schema": message(search_blocks([]) + ok, "schema_enforcement_failed"),
            "no search": message(ok, searches=0),
            "failed search": message(search_blocks([], error="unavailable") + ok),
            "not json": message(search_blocks([]) + [text_block("I found nothing")]),
            "no text": message(search_blocks([])),
            "wrong shape": message(search_blocks([]) + [text_block([1])]),
        }.items():
            with self.subTest(name):
                self.fail(FakeApi(reply=lambda *_: answer))

    def test_a_paused_turn_is_continued_and_counts_as_a_call(self):
        first = message(search_blocks(["https://dsebd.org/a"]), "pause_turn")
        api = FakeApi(reply=lambda subject, n: first if n == 1 else message([text_block({"items": [item()]})], searches=0))
        c = claude(api)
        found, results = c.news("S01", "dse", TODAY)
        self.assertEqual((found, list(results), c.usage()["calls"]), ([item()], ["https://dsebd.org/a"], 2))
        self.assertEqual([m["role"] for m in api.requests[1]["messages"]], ["user", "assistant"])

    def test_a_wrong_request_stops_all_calls_and_names_only_the_refused_site(self):
        text = "key sk-ant-secret: the domain thedailystar.net is not accessible"
        for cls, code in [(anthropic.BadRequestError, 400), (anthropic.AuthenticationError, 401),
                          (anthropic.PermissionDeniedError, 403), (anthropic.NotFoundError, 404)]:
            api = FakeApi(fail=lambda s: status_error(cls, code, text))
            c = self.fail(api)
            with self.assertRaises(news_client.NotChecked):
                c.news("S02", "dse", TODAY)
            self.assertEqual(len(api.requests), 1)
            self.assertEqual(c.stopped, f"the request was refused ({code} {cls.__name__}), site: thedailystar.net")

    def test_three_failures_in_a_row_stop_the_calls(self):
        api = FakeApi(fail=lambda s: None if s == "OK" else status_error(anthropic.RateLimitError, 429, "slow down"))
        c = claude(api)
        for subject in ("A", "B", "OK", "C", "D", "E", "F", "G"):
            with contextlib.suppress(news_client.NotChecked):
                c.news(subject, "dse", TODAY)
        self.assertEqual(api.subjects, ["A", "B", "OK", "C", "D", "E"])
        self.assertIn("3 failures in a row", c.stopped)
        self.assertNotIn("slow down", c.stopped)

    def test_a_timeout_and_an_unknown_error_are_not_checked(self):
        for error in (anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.invalid")), ValueError("x")):
            self.fail(FakeApi(fail=lambda s: error))

    def test_the_call_limit_of_a_run(self):
        api = FakeApi()
        c = claude(api, max_calls=2)
        for subject in ("A", "B", "C"):
            with contextlib.suppress(news_client.NotChecked):
                c.news(subject, "dse", TODAY)
        self.assertEqual(api.subjects, ["A", "B"])
        self.assertEqual(c.stopped, "the limit of 2 calls in one run was reached")

    def test_the_time_limit_of_the_news_step(self):
        now = [0.0]
        api = FakeApi(on_call=lambda s: now.__setitem__(0, now[0] + 550))
        c = news_client.Claude(SETTINGS, DOMAINS, api, clock=lambda: now[0])
        for subject in ("A", "B", "C"):
            with contextlib.suppress(news_client.NotChecked):
                c.news(subject, "dse", TODAY)
        self.assertEqual(api.subjects, ["A", "B"])
        self.assertEqual(api.requests[1]["timeout"], 50)
        self.assertEqual(c.stopped, "the time limit of 600 seconds for news was reached")


class TestRealSdk(unittest.TestCase):
    """The real anthropic package with a transport of our own, so no request leaves the machine."""

    def client(self, *replies):
        self.sent, queue = [], list(replies)

        def answer(request):
            self.sent.append(json.loads(request.content))
            status, body = queue.pop(0)
            return httpx2.Response(status, json=body)

        api = anthropic.Anthropic(api_key="not-a-key", max_retries=0,
                                  http_client=httpx2.Client(transport=httpx2.MockTransport(answer)))
        return claude(api, model="claude-sonnet-5-6")

    def test_a_paused_turn_is_sent_back_and_the_answer_is_read(self):
        first = message(search_blocks(["https://dsebd.org/a"]), "pause_turn").model_dump(mode="json")
        last = message([text_block({"items": [item()]})], searches=0).model_dump(mode="json")
        c = self.client((200, first), (200, last))
        self.assertEqual(c.news("S01", "dse", TODAY), ([item()], {"https://dsebd.org/a": None}))
        self.assertEqual(self.sent[0]["model"], "claude-sonnet-5-6")
        self.assertEqual([b["type"] for b in self.sent[1]["messages"][1]["content"]],
                         ["server_tool_use", "web_search_tool_result"])

    def test_a_refused_request(self):
        error = {"type": "error", "error": {"type": "invalid_request_error", "message": "thedailystar.net is not accessible"}}
        c = self.client((400, error))
        with self.assertRaises(news_client.NotChecked):
            c.news("S01", "dse", TODAY)
        self.assertEqual(c.stopped, "the request was refused (400 BadRequestError), site: thedailystar.net")


class NewsBase(ts.SignalsBase):
    def setUp(self):
        super().setUp()
        del self.cfg["news_unchecked"]  # as in config/markets.json: the lead has not decided it

    def day(self, day=TODAY, api=None, mode="paper", now=None, **settings):
        """A daily run with the fake Claude. api=None means: no key."""
        self.cfg["mode"] = mode
        client = None if api is None else claude(api, **settings)
        with contextlib.redirect_stdout(io.StringIO()):
            return daily.run(self.cfg, self.appr, tc.FakeLive(self.cfg), self.script, self.h, self.rec, today=day,
                             now=now or at(day), news=client)

    def buys(self):
        return sorted(o["sym"] for o in self.rec.get_state("dse")["pending"] if o["side"] == "BUY")

    def first_day_symbols(self):
        """The shares that the first run orders, found without saving anything."""
        probe = FakeApi()
        with mock.patch.object(daily, "process", side_effect=RuntimeError("stop here")):
            with self.assertRaises(RuntimeError):
                self.day(api=probe)
        return [s for s in probe.subjects if s not in ("MARKET", "SUGGEST")]

    def saved_news(self, symbol=None):
        return self.rec.recent_news("dse", symbol, "2026-01-01")

    def rows(self, symbol):
        return [r for r in self.signals() if r["symbol"] == symbol]

    def decisions(self):
        with testdb.connect(testdb.as_user("tradebot_bot")) as c:
            return {r[0]: (r[1], r[2]) for r in c.execute("SELECT signal_id, result, news_ids FROM tradebot.decisions")}

    def suggestions(self):
        with testdb.connect(testdb.as_user("tradebot_bot")) as c:
            return c.execute("SELECT symbol, signal_id, stance FROM tradebot.suggestions ORDER BY symbol, signal_id").fetchall()


class TestDailyNews(NewsBase):
    def test_without_a_key_paper_holds_the_same_and_buys_are_marked_warn(self):
        report = self.day()
        self.day("2026-12-15")
        self.assertEqual(len(self.rec.orders("dse")), 10)
        first = [r for r in self.signals() if r["signal_date"] == TODAY]
        self.assertEqual({(r["news_result"], r["news_checked"], r["news_reason"]) for r in first},
                         {("warn", False, "News was not checked")})
        self.assertIn("News: not checked, no API key", report)
        self.assertEqual([(r["with_news"], r["without_news"]) for r in self.rec.equity("dse", "paper")],
                         [(r["with_news"], r["with_news"]) for r in self.rec.equity("dse", "paper")])

    def test_severe_news_blocks_the_buy_and_the_row_stays(self):
        symbol = self.first_day_symbols()[0]
        report = self.day(api=FakeApi(items={symbol: [HALT]}))
        row, = self.rows(symbol)
        self.assertEqual((row["news_result"], row["news_checked"], row["news_reason"], row["state"]),
                         ("block", True, "Trading halted", "waiting"))
        self.assertNotIn(symbol, self.buys())
        self.assertEqual(len(self.buys()), 9)
        self.assertIn(f"BUY {symbol}: Trading halted", report)
        self.assertEqual(self.decisions()[row["id"]], ("block", [self.saved_news(symbol)[0]["id"]]))
        self.assertIn("9টা নতুন order", self.rec.messages("dse")[-1]["body"])
        self.day("2026-12-15")
        self.assertNotIn(symbol, self.rec.get_state("dse")["positions"])
        self.assertIn(symbol, self.rec.get_state("dse", "nonews")["positions"])
        day2 = self.rec.equity("dse", "paper")[-1]
        self.assertNotEqual(day2["with_news"], day2["without_news"])
        self.assertAlmostEqual(day2["without_news"], self.rec.get_state("dse", "nonews")["equity"])

    def test_a_blocked_row_is_never_marked_filled(self):
        symbol = self.first_day_symbols()[0]
        self.day(api=FakeApi(items={symbol: [HALT]}))
        self.rec.fill_signal("dse", {"symbol": symbol, "side": "BUY", "qty": 1, "price": 10.0, "date": "2026-12-15"})
        self.assertEqual(self.rows(symbol)[0]["state"], "waiting")

    def test_whole_market_news_is_saved_and_blocks_nothing(self):
        report = self.day(api=FakeApi(items={"MARKET": [HALT]}))
        self.assertEqual(len(self.buys()), 10)
        self.assertEqual({r["news_result"] for r in self.signals()}, {"buy"})
        self.assertEqual([n["headline"] for n in self.saved_news()], ["Trading halted"])
        self.assertEqual(self.decisions()[self.signals()[0]["id"]][1], [self.saved_news()[0]["id"]])
        self.assertIn("News: 12 calls", report)  # 10 shares, the market and one call for suggestions

    def test_the_order_of_calls_is_buys_then_held_then_market_then_suggestions(self):
        api = FakeApi()
        self.day(api=api)
        buys = self.buys()
        self.assertEqual(api.subjects, buys_in_order(self) + ["MARKET"])
        api2 = FakeApi(items={s: [item(published="2026-12-15")] for s in buys})
        self.day("2026-12-15", api=api2)
        held = list(self.rec.get_state("dse")["positions"])
        self.assertEqual(api2.subjects, held + ["MARKET", "SUGGEST"])
        self.assertEqual(sorted(held), buys)

    def test_what_is_over_the_call_limit_is_not_checked(self):
        api = FakeApi()
        report = self.day(api=api, max_calls=4)
        results = [r["news_checked"] for r in self.signals()]
        self.assertEqual((len(api.requests), results.count(True), results.count(False)), (4, 4, 6))
        self.assertIn("not checked: 6 shares and the whole market", report)
        self.assertIn("the limit of 4 calls", report)

    def test_the_report_has_the_cost_figures(self):
        report = self.day(api=FakeApi())
        self.assertIn("News: 11 calls, 11 searches, 1100 input tokens, 110 output tokens", report)

    def test_a_refused_request_is_named_in_the_report_without_its_text(self):
        api = FakeApi(fail=lambda s: status_error(anthropic.BadRequestError, 400, "sk-ant-secret thedailystar.net refused"))
        report = self.day(api=api)
        self.assertEqual(len(api.requests), 1)
        self.assertIn("400 BadRequestError), site: thedailystar.net", report)
        everything = report + json.dumps([[m["title"], m["body"]] for m in self.rec.messages("dse")])
        self.assertNotIn("sk-ant", everything)

    def test_no_transaction_is_open_during_a_call(self):
        states = []
        api = FakeApi(on_call=lambda s: states.append(self.rec.db.info.transaction_status))
        self.day(api=api)
        self.assertEqual(set(states), {psycopg.pq.TransactionStatus.IDLE})
        self.assertEqual(len(states), 11)

    def test_the_dry_run_writes_nothing(self):
        def everything():
            with testdb.connect(testdb.as_user("tradebot_bot")) as c:
                return {t: c.execute(f"SELECT count(*), max(xmin::text::bigint) FROM tradebot.{t}").fetchone()
                        for t in ("signals", "equity", "messages", "state", "orders", "news", "decisions", "suggestions",
                                  "paper_days", "safety", "flags")}

        self.day()
        before, seen = everything(), []
        self.day("2026-12-15", api=FakeApi(on_call=lambda s: seen.append(everything())))
        self.assertTrue(seen)
        self.assertEqual(seen, [before] * len(seen))

    def test_a_stop_during_the_news_step_is_obeyed(self):
        def stop(subject):
            if subject == "MARKET":
                self.rec.stop("dse", "client", at(TODAY, "10:00"))

        report = self.day(api=FakeApi(on_call=stop))
        self.assertEqual((self.signals(), self.rec.get_state("dse")["pending"]), ([], []))
        self.assertIn("Stop is on", report)

    def test_a_new_limit_during_the_news_step_is_used(self):
        def limit(subject):
            if subject == "MARKET":
                self.rec.set_capital_limit("dse", 500)

        self.cfg["news_unchecked"] = "buy"
        self.day(api=FakeApi(on_call=limit), mode="alert")
        self.assertEqual({r["available"] for r in self.signals() if not r["low_balance"]} - {50}, set())

    def test_no_calls_under_stop_or_when_the_date_is_done(self):
        self.day()
        api = FakeApi()
        self.day(api=api)
        self.assertEqual(api.requests, [])
        self.rec.stop("dse", "lead", at("2026-12-14", "16:00"))
        self.day("2026-12-15", api=api)
        self.assertEqual(api.requests, [])

    def test_in_alert_without_a_key_every_buy_is_blocked(self):
        self.day(mode="alert")
        self.assertEqual({r["news_result"] for r in self.signals()}, {"block"})
        self.assertEqual(self.rec.get_state("dse", "real")["pending"], [])
        self.assertEqual(self.rec.unanswered("dse", "2026-12-31"), [])
        self.assertEqual([m for m in self.rec.messages("dse") if m["kind"] == "new_order"], [])
        self.assertIsNone(self.rec.get_state("dse", "nonews"))

    def test_saved_severe_news_blocks_when_todays_check_fails(self):
        symbol = self.first_day_symbols()[0]
        self.rec.save_news("dse", symbol, HALT, at(TODAY))
        self.day(api=FakeApi(fail=lambda s: ValueError("x")))
        self.assertEqual(self.rows(symbol)[0]["news_result"], "block")

    def test_reading_a_link_again_never_makes_it_milder(self):
        mild = dict(HALT, event="other", direction="good", headline="All fine", published="2026-12-10")
        first = self.rec.save_news("dse", "S01", HALT, at(TODAY))
        self.assertEqual(self.rec.save_news("dse", "S01", mild, at(TODAY)), first)
        row, = self.saved_news("S01")
        self.assertEqual((row["event"], row["direction"], row["headline"], row["published"]),
                         ("trading_halt", "bad", "Trading halted", TODAY))
        worse = dict(item("https://dsebd.org/b"), event="earnings")
        self.rec.save_news("dse", "S01", worse, at(TODAY))
        self.rec.save_news("dse", "S01", dict(worse, event="default_or_fraud", headline="Fraud"), at(TODAY))
        self.assertEqual(self.saved_news("S01")[1]["event"], "default_or_fraud")

    def test_a_suggestion_is_saved_and_changes_no_decision(self):
        symbols = self.first_day_symbols()
        found = {s: [item(f"https://dsebd.org/{s}", direction="neutral")] for s in symbols}
        outcomes = []
        for stance in ("caution", "favourable"):
            self.rec = testdb.fresh()
            self.addCleanup(self.rec.close)
            self.setUp_data()
            says = {s: {"stance": stance, "text": BANGLA, "urls": [f"https://dsebd.org/{s}"]} for s in symbols}
            says[symbols[1]] = {"stance": stance, "text": BANGLA, "urls": ["https://dsebd.org/invented"]}
            self.day(api=FakeApi(items=found, suggestions=says))
            outcomes.append((self.buys(), [(r["id"], r["news_result"], r["suggested_qty"]) for r in self.signals()],
                             self.decisions()))
            saved = self.suggestions()
            self.assertEqual({s[0] for s in saved}, set(symbols) - {symbols[1]})
            self.assertEqual({s[2] for s in saved}, {stance})
        self.assertEqual(outcomes[0], outcomes[1])

    def setUp_data(self):
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", 100000)


def buys_in_order(case):
    return [o["sym"] for o in case.rec.get_state("dse")["pending"] if o["side"] == "BUY"]


class NoFill(tc.FakeLive):
    """Every price is locked at the upper limit, so no buy fills and the next run signals it again."""

    def locked(self, row, prev, side):
        return side == "up"


class TestAKeptRow(NewsBase):
    """Two runs that are saved before the same opening give the same trade date, so the second finds the rows of the
    first still waiting, under the same ids."""

    def saved_on_the_16th(self, day, mode, plugin, items):
        self.cfg["mode"] = mode
        api = FakeApi(items=items)
        with contextlib.redirect_stdout(io.StringIO()):
            return daily.run(self.cfg, self.appr, plugin(self.cfg), self.script, self.h, self.rec, today=day,
                             now=at("2026-12-16", "08:00"), news=claude(api, max_calls=100))

    def start(self, mode, low):
        self.rec = testdb.fresh()
        self.addCleanup(self.rec.close)
        self.setUp_data()
        self.cfg["start_cash"] = 100 if low else 100000
        self.rec.set_capital_limit("dse", 100 if low else 100000)
        return (tc.FakeLive if low else NoFill), ("paper" if mode == "paper" else "real")

    setUp_data = TestDailyNews.setUp_data

    def halts(self):
        return {f"S{i:02d}": [item(f"https://dsebd.org/{i}", "trading_halt")] for i in range(30)}

    def assert_rows_match_the_book(self, mode, book, low):
        pending = {o["sym"] for o in self.rec.get_state("dse", book)["pending"] if o["side"] == "BUY"}
        rows = [r for r in self.signals("waiting") if r["side"] == "BUY" and r["news_result"] != "block"]
        if mode == "alert":  # a low balance row of the real book has no order in the book
            rows = [r for r in rows if not r["low_balance"]]
        self.assertEqual(pending, {r["symbol"] for r in rows})

    def both_runs(self, first_items, second_items, check):
        for mode in ("paper", "alert"):
            for low in (False, True):
                with self.subTest(mode=mode, low=low):
                    plugin, book = self.start(mode, low)
                    self.saved_on_the_16th("2026-12-14", mode, plugin, first_items)
                    self.assert_rows_match_the_book(mode, book, low)
                    before = {r["id"]: r for r in self.signals()}
                    self.assertTrue(before)
                    self.assertEqual({r["low_balance"] for r in before.values()}, {low})
                    report = self.saved_on_the_16th("2026-12-15", mode, plugin, second_items)
                    kept = [r for r in self.signals("waiting") if r["id"] in before]
                    self.assertTrue(kept)
                    self.assert_rows_match_the_book(mode, book, low)
                    check(before, kept, report)

    def warnings(self):
        return {m["signal_id"] for m in self.rec.messages("dse") if m["kind"] == "warning" and m["signal_id"]}

    def test_a_stricter_result_reaches_the_kept_row(self):
        def check(before, kept, report):
            self.assertEqual({before[r["id"]]["news_result"] for r in kept}, {"buy"})
            self.assertEqual({(r["news_result"], r["news_checked"], r["news_reason"]) for r in kept},
                             {("block", True, "Headline")})
            self.assertEqual({self.decisions()[r["id"]][0] for r in kept}, {"block"})
            self.assertTrue(all(self.decisions()[r["id"]][1] for r in kept))  # the news behind it
            self.assertEqual(self.warnings(), {r["id"] for r in kept})
            listed = report.split("Orders for the next trading day")[1].split("Open positions")[0]
            for r in kept:
                self.assertNotIn(f"  BUY {r['symbol']}:", listed.split("Blocked by news")[0])
                self.assertNotIn(f"  {r['symbol']}:", listed)  # also not as a low balance suggestion
                self.assertIn(f"BUY {r['symbol']}: Headline", listed)

        self.both_runs({}, self.halts(), check)

    def test_a_milder_result_changes_nothing_and_the_buy_stays_out(self):
        def check(before, kept, report):
            self.assertEqual({(r["news_result"], r["news_reason"]) for r in kept}, {("block", "Headline")})
            self.assertEqual({self.decisions()[r["id"]][0] for r in kept}, {"block"})
            self.assertEqual(self.warnings(), set())
            listed = report.split("Orders for the next trading day")[1].split("Open positions")[0]
            self.assertIn(f"BUY {kept[0]['symbol']}: Headline", listed.split("Blocked by news")[1])

        self.both_runs(self.halts(), {}, check)

    def test_a_blocked_row_that_was_skipped_keeps_its_buy_out(self):
        plugin, book = self.start("alert", False)
        self.saved_on_the_16th("2026-12-14", "alert", plugin, self.halts())
        skipped = self.signals("waiting")[0]
        self.server("UPDATE signals SET state = 'skipped' WHERE id = %s", (skipped["id"],))
        self.saved_on_the_16th("2026-12-15", "alert", plugin, {})
        self.assertNotIn(skipped["symbol"], {o["sym"] for o in self.rec.get_state("dse", book)["pending"]})


class TestBookWithoutNews(NewsBase):
    def books(self):
        return self.rec.get_state("dse"), self.rec.get_state("dse", "nonews")

    def assert_same_books(self):
        paper, twin = self.books()
        self.assertEqual({k: v for k, v in paper.items() if k != "seen_resume"},
                         {k: v for k, v in twin.items() if k != "seen_resume"})

    def test_with_no_news_checked_both_are_equal(self):
        self.day()
        report = self.day("2026-12-15")
        self.assert_same_books()
        self.assertIn("Without news:", report)

    def test_it_follows_stop_and_resume(self):
        self.day()
        self.rec.stop("dse", "lead", at(TODAY, "16:00"))
        self.day("2026-12-15")
        self.assertEqual(self.books()[1]["pending"], [])
        self.rec.resume("dse", "lead", at("2026-12-15", "16:00"), True)
        self.day("2026-12-16")
        self.assert_same_books()

    def test_it_follows_a_long_gap_and_the_loss_limit(self):
        self.day()
        self.day("2026-12-15")
        for name in ("paper", "nonews"):
            state = self.rec.get_state("dse", name)
            state["peak"] = state["peak"] * 2
            self.rec.put_state("dse", state, name)
        self.day("2026-12-16")
        self.assertEqual([s["halted"] for s in self.books()], [True, True])
        self.assert_same_books()
        self.day("2027-09-01")
        self.assert_same_books()

    def test_it_is_started_again_from_the_paper_book_when_it_fell_behind(self):
        self.day()
        self.day("2026-12-15")
        self.rec.put_state("dse", dict(self.books()[1], cash=1.0, last_date="2026-01-01"), "nonews")
        self.day("2026-12-16")
        self.assert_same_books()

    def test_it_sends_nothing(self):
        symbol = self.first_day_symbols()[0]
        self.day(api=FakeApi(items={symbol: [HALT]}))
        self.day("2026-12-15")
        self.assertEqual(len(self.rec.orders("dse")), 9)
        self.assertEqual(len(self.rows(symbol)), 2)  # blocked on the first day, signalled again on the second


class TestNewsCommand(NewsBase):
    def check(self, api, now=None, mode="paper"):
        self.cfg["mode"] = mode
        with contextlib.redirect_stdout(io.StringIO()):
            return news.recheck(self.cfg, self.appr, tc.FakeLive(self.cfg), self.script, self.h, self.rec,
                                claude(api) if api else None, now or at(TODAY, "20:00"))

    def warnings(self):
        return [m for m in self.rec.messages("dse") if m["kind"] == "warning"]

    def test_new_severe_news_blocks_a_waiting_buy(self):
        self.day()
        symbol = self.buys()[0]
        text = self.check(FakeApi(items={symbol: [HALT]}))
        row, = self.rows(symbol)
        self.assertEqual((row["news_result"], row["news_checked"], row["news_reason"], row["state"]),
                         ("block", True, "Trading halted", "waiting"))
        self.assertNotIn(symbol, self.buys())
        self.assertEqual([m["signal_id"] for m in self.warnings()], [row["id"]])
        self.assertIn("calls", text)
        last = self.rec.messages("dse")[-1]
        self.assertEqual((last["kind"], last["title"]), ("report", "DSE (নকল টাকা): খবর যাচাই"))

    def test_it_never_makes_a_result_milder(self):
        symbol = self.first_day_symbols()[0]
        self.day(api=FakeApi(items={symbol: [item()]}))
        self.check(FakeApi())
        self.assertEqual(self.rows(symbol)[0]["news_result"], "warn")
        self.check(FakeApi(fail=lambda s: ValueError("x")))
        self.assertEqual(self.rows(symbol)[0]["news_result"], "warn")

    def test_a_failed_check_of_a_real_book_changes_nothing(self):
        self.cfg["news_unchecked"] = "warn"
        self.day(mode="alert")
        del self.cfg["news_unchecked"]
        self.check(FakeApi(fail=lambda s: ValueError("x")), mode="alert")
        self.assertEqual({r["news_result"] for r in self.signals()}, {"warn"})

    def test_a_placed_order_keeps_its_row_and_gets_a_warning(self):
        self.cfg["news_unchecked"] = "buy"
        self.day(mode="alert")
        row = self.signals("waiting")[0]
        self.server("UPDATE signals SET state = 'placed' WHERE id = %s", (row["id"],))
        api = FakeApi(items={row["symbol"]: [HALT]})
        self.check(api, mode="alert")
        self.assertIn(row["symbol"], api.subjects)
        self.assertEqual((self.row(row["id"])["news_result"], self.row(row["id"])["state"]), ("buy", "placed"))
        self.assertIn(row["symbol"], self.warnings()[0]["body"])
        self.check(FakeApi(items={row["symbol"]: [HALT]}), mode="alert")
        self.assertEqual(len(self.warnings()), 1)

    def test_a_held_share_is_checked_and_nothing_is_sold(self):
        self.day()
        self.day("2026-12-15")
        held = list(self.rec.get_state("dse")["positions"])[0]
        before = self.rec.get_state("dse")
        api = FakeApi(items={held: [dict(HALT, published="2026-12-15")]})
        self.check(api, now=at("2026-12-15", "20:00"))
        self.assertIn(held, api.subjects)
        self.assertEqual(self.rec.get_state("dse"), before)
        self.assertEqual([n["headline"] for n in self.saved_news(held)], ["Trading halted"])

    def test_paper_is_not_blocked_after_the_market_opened(self):
        self.day()  # trade date 2026-12-15
        symbol = self.buys()[0]
        self.check(FakeApi(items={symbol: [HALT]}), now=at("2026-12-15", "11:00"))
        self.assertEqual(self.rows(symbol)[0]["news_result"], "warn")
        self.assertIn(symbol, self.buys())

    def test_without_a_key_or_under_stop_no_call_is_made(self):
        self.day()
        self.assertIn("no API key", self.check(None))
        self.rec.stop("dse", "lead", at(TODAY, "16:00"))
        api = FakeApi()
        self.assertIn("Stop is on", self.check(api))
        self.assertEqual(api.requests, [])

    def test_the_command_exists(self):
        with mock.patch.object(run.news, "recheck") as recheck, mock.patch.object(run, "setup") as setup:
            setup.return_value = (self.cfg, None, self.script, self.h)
            with mock.patch.object(config, "approvals", return_value={}):
                run.command(mock.Mock(command="news", market="dse"), self.rec)
        recheck.assert_called_once()


class TestTwoWritersAtOnce(NewsBase):
    def test_a_second_run_waits_for_the_book(self):
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        got = threading.Event()

        def second():
            with other.transaction():
                other.lock_book("dse")
                got.set()

        with self.rec.transaction():
            self.rec.lock_book("dse")
            thread = threading.Thread(target=second)
            thread.start()
            self.assertFalse(got.wait(0.3))
        thread.join(10)
        self.assertTrue(got.is_set())

    def test_news_does_not_overwrite_the_book_of_a_daily_run(self):
        self.day()
        symbol = self.buys()[0]
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)

        def command():
            with mock.patch.object(news.notify, "show"):
                news.recheck(self.cfg, self.appr, tc.FakeLive(self.cfg), self.script, self.h, other,
                             claude(FakeApi(items={symbol: [HALT]})), at(TODAY, "20:00"))

        thread = threading.Thread(target=command)
        real_process = daily.process

        def process(*args):
            thread.start()
            thread.join(1)
            self.assertTrue(thread.is_alive())  # it waits until this run is saved
            return real_process(*args)

        with mock.patch.object(daily, "process", process):
            self.day("2026-12-15")
        thread.join(10)
        state = self.rec.get_state("dse")
        self.assertEqual(state["last_date"], "2026-12-15")
        self.assertIn(symbol, state["positions"])


if __name__ == "__main__":
    unittest.main()
