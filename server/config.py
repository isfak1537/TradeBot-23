"""Settings for the server. They come from the environment only, never from code.

The server refuses to start when a setting is missing or weak. Error messages name the setting
but never show its value.
"""
import os
from dataclasses import dataclass
from typing import Mapping, Optional

from psycopg.conninfo import conninfo_to_dict
import psycopg

from argon2 import extract_parameters
from argon2.exceptions import InvalidHashError

MIN_SECRET_BYTES = 32
MIN_DISTINCT_CHARS = 8
MAX_PASSWORD_LENGTH = 256  # login refuses longer passwords (422), so a hash for one could never be used


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    data_mode: str
    username: str
    password_hash: str
    login_secret: str
    database_url: Optional[str] = None  # only in real mode; never printed
    web_dir: Optional[str] = None  # the built website; None: the server answers the API only

SERVER_DB_USER = "tradebot_server"  # the only database user the server may use (see docs/DATABASE_SETUP.md)


def _need(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if value is None or not value.strip():
        raise ConfigError(f"{name} is not set")
    return value.strip()


def _database_url(env: Mapping[str, str]) -> str:
    """The server reads the database as tradebot_server and as nobody else, so it cannot write what only the bot writes."""
    url = _need(env, "API_DATABASE_URL")
    try:
        user = conninfo_to_dict(url).get("user")
    except psycopg.ProgrammingError:
        raise ConfigError("API_DATABASE_URL is not a valid PostgreSQL URL") from None  # never show it: it may hold a password
    if user != SERVER_DB_USER:
        raise ConfigError(f"API_DATABASE_URL must use the database user {SERVER_DB_USER}")
    return url


def _web_dir(env: Mapping[str, str]) -> Optional[str]:
    folder = (env.get("WEB_DIR") or "").strip()
    if not folder:
        return None
    if not os.path.isfile(os.path.join(folder, "index.html")):
        raise ConfigError("WEB_DIR has no index.html. Build the website first (see app/README.md)")
    return folder


def load_settings(env: Mapping[str, str]) -> Settings:
    data_mode = _need(env, "TRADEBOT_DATA")
    if data_mode not in ("fake", "real"):
        raise ConfigError("TRADEBOT_DATA must be 'fake' or 'real'")
    database_url = _database_url(env) if data_mode == "real" else None

    username = _need(env, "APP_USERNAME")

    password_hash = _need(env, "APP_PASSWORD_HASH")
    try:
        extract_parameters(password_hash)
    except InvalidHashError:
        raise ConfigError("APP_PASSWORD_HASH is not an Argon2 hash. Make one with: python -m server.make_hash") from None

    secret = _need(env, "APP_LOGIN_SECRET")
    if len(secret.encode("utf-8")) < MIN_SECRET_BYTES or len(set(secret)) < MIN_DISTINCT_CHARS:
        raise ConfigError(
            f"APP_LOGIN_SECRET is too weak: use at least {MIN_SECRET_BYTES} random bytes "
            "(for example python -c \"import secrets; print(secrets.token_hex(32))\")"
        )

    return Settings(data_mode=data_mode, username=username, password_hash=password_hash, login_secret=secret,
                    database_url=database_url, web_dir=_web_dir(env))
