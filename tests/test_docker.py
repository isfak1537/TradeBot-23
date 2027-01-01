"""The Docker files (compose.yaml, docker/). These read the files only; Docker is not needed."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class TestDocker(unittest.TestCase):
    def test_every_published_port_is_for_this_computer_only(self):
        ports = re.findall(r'^\s+- "([^"]*:\d+)"$', read("compose.yaml"), re.M)
        self.assertEqual(len(ports), 2)
        for port in ports:
            self.assertTrue(port.startswith("127.0.0.1:"), port)

    def test_passwords_come_from_the_env_file_and_are_never_written_here(self):
        compose = read("compose.yaml")
        values = re.findall(r"^\s+\w*(?:PASSWORD|SECRET|KEY|HASH)\w*: (.*)$", compose, re.M)
        self.assertTrue(values)
        for value in values:
            self.assertTrue(value.startswith("${"), value)
        self.assertNotRegex(compose, r"postgresql://\w+:[^@/]+@")

    def test_the_server_gets_no_password_but_its_own(self):
        web = read("compose.yaml").split("\n  web:\n")[1].split("\n  bot:\n")[0]
        self.assertIn("postgresql://tradebot_server@db:5432/tradebot", web)
        for other in ("TRADEBOT_OWNER_PASSWORD", "TRADEBOT_BOT_PASSWORD", "POSTGRES_PASSWORD"):
            self.assertNotIn(other, web)

    def test_secrets_and_local_data_never_enter_the_image(self):
        ignored = read(".dockerignore").splitlines()
        self.assertEqual(ignored[0:1], ["*"])  # nothing goes in unless it is named below
        allowed = {line[1:] for line in ignored if line.startswith("!")}
        self.assertEqual(allowed, {"requirements.txt", "run.py", "core", "plugins", "strategies", "server"})

    def test_the_example_file_has_names_only(self):
        for line in read(".env.example").splitlines():
            if line and not line.startswith("#"):
                self.assertTrue(line.endswith("="), line.split("=")[0])


if __name__ == "__main__":
    unittest.main()
