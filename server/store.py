"""The Store is the shelf the server reads from.

FakeStore holds invented data; RealStore reads and writes the bot's database.
The server code stays the same because it only talks to this interface.
"""
from abc import ABC, abstractmethod
from typing import Optional


class NotAllowed(Exception):
    """The order or market state does not allow this (HTTP 409). The message never repeats caller input."""


class Invalid(Exception):
    """A field is wrong in a way only the store can see (HTTP 422). The message is the field name."""


class PasswordNeeded(Exception):
    """This resume needs the client's password (no undo window left, or the market is halted)."""


class Store(ABC):
    @abstractmethod
    def home(self) -> list[dict]:
        """One entry per market, in the shape of /v1/home."""

    @abstractmethod
    def list_orders(self, market: Optional[str] = None, date: Optional[str] = None, state: Optional[str] = None) -> list[dict]:
        """Orders in the list shape. `date` means trade_date."""

    @abstractmethod
    def get_order(self, order_id: str) -> Optional[dict]:
        """One order in the detail shape, or None."""

    # Every method below returns None when the order or market does not exist (the server answers 404).

    @abstractmethod
    def confirm(self, order_id: str, state: str, qty: Optional[float], price: Optional[float]) -> Optional[dict]:
        """state is "placed" or "filled". A filled call replaces the earlier quantity and price. Returns the detail shape."""

    @abstractmethod
    def skip(self, order_id: str, reason: Optional[str]) -> Optional[dict]:
        """Returns the detail shape."""

    @abstractmethod
    def stop(self, market: str) -> Optional[dict]:
        """market is one market or "all". Returns {market, stopped, undo_until}."""

    @abstractmethod
    def resume(self, market: str, password_ok: bool) -> Optional[dict]:
        """Raises NotAllowed if the market is neither stopped nor halted, PasswordNeeded if the password is needed
        and password_ok is False."""

    @abstractmethod
    def safety(self, market: str) -> Optional[dict]:
        """In the shape of /v1/safety."""

    @abstractmethod
    def set_capital_limit(self, market: str, max_capital: float) -> Optional[dict]:
        """The password was already checked by the server. Keeps the change with its time."""

    @abstractmethod
    def positions(self, market: Optional[str] = None) -> list[dict]:
        """In the shape of /v1/positions."""

    @abstractmethod
    def news(self, market: Optional[str] = None, symbol: Optional[str] = None) -> list[dict]:
        """In the shape of /v1/news."""

    @abstractmethod
    def results(self, market: str) -> Optional[dict]:
        """In the shape of /v1/results."""

    @abstractmethod
    def register_device(self, installation_id: str, platform: str) -> bool:
        """Safe to call twice with the same phone."""

    @abstractmethod
    def remove_device(self, installation_id: str) -> None:
        """No more notifications to this phone, until it registers again. An unknown id changes nothing."""
