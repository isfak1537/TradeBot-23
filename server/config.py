"""Settings for the server. They come from the environment only, never from code.

The server refuses to start when a setting is missing or weak. Error messages name the setting
but never show its value.
"""
from dataclasses import dataclass
from typing import Mapping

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


def _need(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if value is None or not value.strip():
        raise ConfigError(f"{name} is not set")
    return value.strip()


def load_settings(env: Mapping[str, str]) -> Settings:
    data_mode = _need(env, "TRADEBOT_DATA")
    if data_mode == "real":
        raise ConfigError("TRADEBOT_DATA=real is not built yet (task P5). Use TRADEBOT_DATA=fake")
    if data_mode != "fake":
        raise ConfigError("TRADEBOT_DATA must be 'fake' for now")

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

    return Settings(data_mode=data_mode, username=username, password_hash=password_hash, login_secret=secret)
