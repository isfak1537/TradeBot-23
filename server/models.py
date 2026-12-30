"""The shapes the server sends and receives. They follow docs/API.md exactly."""
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, StrictFloat, StrictInt, model_validator

from .config import MAX_PASSWORD_LENGTH

MarketName = Literal["dse", "cse", "binance", "us"]
Mode = Literal["off", "paper", "alert", "live"]
Side = Literal["BUY", "SELL"]
OrderState = Literal["waiting", "placed", "filled", "skipped", "rejected", "expired"]
NewsResult = Literal["buy", "warn", "block", "sell"]
Direction = Literal["good", "bad", "neutral"]
# Shares are whole numbers (30). Crypto can be fractional (0.015). Whole numbers stay whole in the answer.
Quantity = Union[int, float]
Number = Union[StrictInt, StrictFloat]  # a real JSON number: never text, never true/false
# Sanity limits: the contract names none. They also keep a huge number (1 followed by 400 zeros) from ever reaching
# float(), which would crash. A comparison between an int and a float never overflows, so this check is safe.
MAX_CAPITAL = 1e12
MAX_QTY = 1e9
MAX_PRICE = 1e9


def _within(v, upper) -> bool:
    return 0 < v <= upper  # also false for nan and inf
Event = Literal[
    "trading_halt", "z_category", "regulator_action", "audit_problem", "default_or_fraud", "earnings",
    "dividend", "ownership_change", "price_sensitive", "policy_or_economy", "market_move", "other",
]


class Health(BaseModel):
    ok: bool
    time: str


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class LoginResponse(BaseModel):
    token: str
    expires_at: str


class LogoutRequest(BaseModel):
    installation_id: Optional[str] = Field(default=None, min_length=1, max_length=256)


class LogoutResponse(BaseModel):
    logged_out: bool


class LastRun(BaseModel):
    ok: bool
    finished_at: str
    message: str


class HomeMarket(BaseModel):
    market: MarketName
    currency: str
    mode: Mode
    stopped: bool
    halted: bool
    prices_date: str
    value: float
    cash: float
    change_pct: float
    orders_waiting: int
    last_run: LastRun


class Home(BaseModel):
    markets: list[HomeMarket]


class Order(BaseModel):
    id: str
    market: MarketName
    currency: str
    trade_date: str
    symbol: str
    side: Side
    suggested_qty: Quantity
    last_close: float
    low_balance: bool
    available: Optional[float]
    one_share_cost: Optional[float]
    state: OrderState
    filled_qty: Quantity
    filled_price: Optional[float]
    news_result: NewsResult
    needs_confirm: bool


class NewsItem(BaseModel):
    headline: str
    event: Event
    direction: Direction
    url: str
    published: str


class ClaudeSuggestion(BaseModel):
    stance: Literal["caution", "neutral", "favourable"]
    text: str
    urls: list[str]


class OrderDetail(Order):
    reason: str
    news_reason: Optional[str]
    news_checked: bool
    news: list[NewsItem]
    claude_suggestion: Optional[ClaudeSuggestion]


class OrderList(BaseModel):
    orders: list[Order]


class ConfirmRequest(BaseModel):
    state: Literal["placed", "filled"]
    qty: Optional[Number] = None
    price: Optional[Number] = None

    @model_validator(mode="after")
    def _check(self):
        for v, upper in ((self.qty, MAX_QTY), (self.price, MAX_PRICE)):
            if v is not None and not _within(v, upper):
                raise ValueError("qty and price must be above 0 and not huge")
        has = (self.qty is not None, self.price is not None)
        if self.state == "filled" and has != (True, True):
            raise ValueError("filled needs qty and price")
        if self.state == "placed" and any(has):
            raise ValueError("placed takes no qty or price")
        return self


class SkipRequest(BaseModel):
    reason: Optional[str] = Field(default=None, max_length=500)


class StopRequest(BaseModel):
    market: Union[MarketName, Literal["all"]]


class StopResponse(BaseModel):
    market: Union[MarketName, Literal["all"]]
    stopped: bool
    undo_until: str


class ResumeRequest(BaseModel):
    market: MarketName
    password: Optional[str] = Field(default=None, max_length=MAX_PASSWORD_LENGTH)


class ResumeResponse(BaseModel):
    market: MarketName
    stopped: bool
    halted: bool


class SafetyCheck(BaseModel):
    id: str
    ok: bool


class Safety(BaseModel):
    market: MarketName
    currency: str
    mode: Mode
    requested_mode: Mode
    max_capital: Optional[float]
    capital_used: float
    daily_loss_limit_pct: float
    total_loss_limit_pct: float
    stop_value: Optional[float]
    paper_days: int
    paper_days_required: int
    checks: list[SafetyCheck]
    checked_at: Optional[str]


class CapitalLimitRequest(BaseModel):
    market: MarketName
    max_capital: Number
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)

    @model_validator(mode="after")
    def _check(self):
        if not _within(self.max_capital, MAX_CAPITAL):
            raise ValueError("max_capital")
        return self


class CapitalLimitResponse(BaseModel):
    market: MarketName
    currency: str
    max_capital: float
    changed_at: str


class Position(BaseModel):
    market: MarketName
    currency: str
    symbol: str
    qty: Quantity
    avg_price: float
    last_close: float
    bought_on: str
    profit: float
    sell_signal: bool


class PositionList(BaseModel):
    positions: list[Position]


class NewsEntry(BaseModel):
    market: MarketName
    symbol: Optional[str]
    headline: str
    event: Event
    direction: Direction
    url: str
    published: str
    checked_at: str


class NewsList(BaseModel):
    news: list[NewsEntry]


class CurvePoint(BaseModel):
    date: str
    with_news: float
    without_news: float


class Results(BaseModel):
    market: MarketName
    currency: str
    mode: Mode
    start_value: float
    value: float
    change_pct: float
    trades: int
    wins: int
    max_drawdown_pct: float
    paper_days: int
    paper_days_required: int
    backtest_passed: bool
    curve: list[CurvePoint]


class DeviceRequest(BaseModel):
    installation_id: str = Field(min_length=1, max_length=256)
    platform: Literal["android", "ios"]


class DeviceResponse(BaseModel):
    registered: bool
