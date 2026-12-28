"""Makes the password hash for APP_PASSWORD_HASH without ever showing the password.

Run:  python -m server.make_hash
It asks for the password twice (nothing is shown while you type) and prints only the hash.
"""
import getpass

from argon2 import PasswordHasher

MIN_LENGTH = 12


def hash_password(password: str) -> str:
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Use at least {MIN_LENGTH} characters")
    return PasswordHasher().hash(password)  # Argon2id with the library's current defaults


def main() -> None:
    first = getpass.getpass("New password (not shown): ")
    second = getpass.getpass("Again: ")
    if first != second:
        raise SystemExit("The two entries differ. Nothing was made.")
    try:
        print(hash_password(first))
    except ValueError as e:
        raise SystemExit(str(e))


if __name__ == "__main__":
    main()
