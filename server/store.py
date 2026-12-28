"""The Store is the shelf the server reads from.

P1 uses FakeStore (invented data). Task P5 adds a real one that reads the bot's database.
The server code stays the same because it only talks to this interface.
"""
from abc import ABC, abstractmethod
from typing import Optional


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
