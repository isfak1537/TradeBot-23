"""The server files in deploy/ (task P7). These read the files only; nothing connects to a server."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def settings(text):
    """name -> list of values, comments left out."""
    found = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            found.setdefault(name, []).append(value)
    return found


class TestService(unittest.TestCase):
    def setUp(self):
        self.unit = settings(read("deploy", "tradebot-api.service"))

    def test_runs_as_its_own_user_without_admin_rights(self):
        self.assertEqual(self.unit["User"], ["tradebot-api"])
        self.assertEqual(self.unit["NoNewPrivileges"], ["true"])
        self.assertNotIn("AmbientCapabilities", self.unit)

    def test_listens_on_this_machine_only_and_trusts_only_the_local_proxy(self):
        command = self.unit["ExecStart"][0].split()
        self.assertEqual(command[command.index("--host") + 1], "127.0.0.1")
        self.assertIn("--proxy-headers", command)
        self.assertEqual(command[command.index("--forwarded-allow-ips") + 1], "127.0.0.1")

    def test_restarts_after_a_crash(self):
        self.assertEqual(self.unit["Restart"], ["always"])

    def test_holds_no_setting_of_the_app(self):
        self.assertEqual(self.unit["EnvironmentFile"], ["/etc/tradebot/api.env"])
        for value in self.unit.get("Environment", []):
            self.assertTrue(value.startswith("PGPASSFILE="), value)  # a path, not a password


class TestPushTimer(unittest.TestCase):
    def test_the_sender_runs_as_the_api_user_with_the_same_settings(self):
        unit = settings(read("deploy", "tradebot-push.service"))
        self.assertEqual((unit["Type"], unit["User"], unit["NoNewPrivileges"]),
                         (["oneshot"], ["tradebot-api"], ["true"]))
        self.assertEqual(unit["EnvironmentFile"], ["/etc/tradebot/api.env"])
        self.assertTrue(unit["ExecStart"][0].endswith("-m server.send_push"))

    def test_it_runs_every_five_minutes(self):
        timer = settings(read("deploy", "tradebot-push.timer"))
        self.assertEqual((timer["OnUnitActiveSec"], timer["WantedBy"]), (["5min"], ["timers.target"]))


class TestEnvExample(unittest.TestCase):
    def test_has_the_names_the_server_reads_and_no_values(self):
        found = settings(read("deploy", "api.env.example"))
        self.assertEqual(sorted(found), ["API_DATABASE_URL", "APP_LOGIN_SECRET", "APP_PASSWORD_HASH",
                                         "APP_USERNAME", "FIREBASE_CREDENTIALS_FILE", "TRADEBOT_DATA"])
        self.assertEqual({v for values in found.values() for v in values}, {""})


class TestCaddyfile(unittest.TestCase):
    def setUp(self):
        self.lines = [line.strip() for line in read("deploy", "Caddyfile").splitlines()
                      if line.strip() and not line.strip().startswith("#")]

    def test_sends_requests_to_the_local_server(self):
        self.assertIn("reverse_proxy 127.0.0.1:8000", self.lines)

    def test_does_not_trust_addresses_a_client_sends(self):
        self.assertFalse([line for line in self.lines if "trusted_proxies" in line or "header_up" in line])

    def test_limits_the_size_of_a_request(self):
        self.assertTrue([line for line in self.lines if re.fullmatch(r"max_size \d+KB", line)])

    def test_does_not_turn_https_off(self):
        self.assertFalse([line for line in self.lines if line.startswith("http://") or line.startswith("auto_https")])


if __name__ == "__main__":
    unittest.main()
