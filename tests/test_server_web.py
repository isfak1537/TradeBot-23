"""The server also serves the built website (WEB_DIR). Invented settings, no network, no database."""
import os
import tempfile
import unittest

from argon2 import PasswordHasher
from fastapi.testclient import TestClient

from server.app import create_app_from_env

ENV = {"TRADEBOT_DATA": "fake", "APP_USERNAME": "client",
       "APP_PASSWORD_HASH": PasswordHasher().hash("invented-password-123"),
       "APP_LOGIN_SECRET": "invented-secret-0123456789-abcdefghijklmnop"}


class TestWebsite(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.web = os.path.join(folder.name, "web")
        os.mkdir(self.web)
        for where, name, text in ((self.web, "index.html", "<title>TradeBot-23</title>"),
                                  (self.web, "main.dart.js", "// the app"),
                                  (folder.name, "secret.txt", "not for the web")):
            with open(os.path.join(where, name), "w", encoding="utf-8") as f:
                f.write(text)
        self.client = TestClient(create_app_from_env({**ENV, "WEB_DIR": self.web}))

    def test_serves_the_website_without_a_login(self):
        self.assertIn("TradeBot-23", self.client.get("/").text)
        self.assertEqual(self.client.get("/main.dart.js").status_code, 200)

    def test_the_api_still_answers_and_still_needs_a_login(self):
        self.assertEqual(self.client.get("/health").status_code, 200)
        self.assertEqual(self.client.get("/v1/home").status_code, 401)
        login = self.client.post("/v1/login", json={"username": "client", "password": "invented-password-123"})
        self.assertEqual(login.status_code, 200)

    def test_an_unknown_path_gives_the_usual_error(self):
        answer = self.client.get("/v1/nothing")
        self.assertEqual((answer.status_code, answer.json()["error"]["code"]), (404, "not_found"))

    def test_nothing_outside_the_folder_is_served(self):
        for path in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/..%5csecret.txt"):
            self.assertNotIn("not for the web", self.client.get(path).text, path)

    def assert_protected(self, answer, path):
        self.assertEqual(answer.headers.get("content-security-policy"), "frame-ancestors 'none'", path)
        self.assertEqual(answer.headers.get("x-content-type-options"), "nosniff", path)
        self.assertEqual(answer.headers.get("referrer-policy"), "no-referrer", path)

    def test_no_other_site_can_frame_the_website_or_the_api(self):
        for path in ("/", "/main.dart.js", "/health", "/v1/home", "/v1/nothing", "/missing.js"):
            self.assert_protected(self.client.get(path), path)

    def test_the_browser_checks_for_a_new_website_every_time(self):
        for path in ("/", "/index.html", "/main.dart.js"):
            first = self.client.get(path)
            self.assertEqual(first.headers.get("cache-control"), "no-cache", path)
            again = self.client.get(path, headers={"If-None-Match": first.headers["etag"]})
            self.assertEqual((again.status_code, again.headers.get("cache-control")), (304, "no-cache"), path)
            self.assert_protected(again, path)

    def test_the_headers_are_there_without_a_website_too(self):
        self.assert_protected(TestClient(create_app_from_env(ENV)).get("/health"), "/health")

    def test_without_the_setting_there_is_no_website(self):
        self.assertEqual(TestClient(create_app_from_env(ENV)).get("/").status_code, 404)

    def test_a_folder_without_a_website_stops_the_server(self):
        with self.assertRaises(SystemExit) as stop:
            create_app_from_env({**ENV, "WEB_DIR": os.path.dirname(self.web)})
        self.assertIn("WEB_DIR", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
