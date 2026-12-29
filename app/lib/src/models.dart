/// The shapes the server sends. They follow docs/API.md. A missing or wrong field throws, and the API client turns
/// that into an ApiProblem, so a broken answer never reaches the screens.
class LastRun {
  const LastRun({required this.ok, required this.finishedAt, required this.message});

  factory LastRun.fromJson(Map<String, dynamic> j) =>
      LastRun(ok: j['ok'] as bool, finishedAt: j['finished_at'] as String, message: j['message'] as String);

  final bool ok;
  final String finishedAt;
  final String message;
}

class MarketHome {
  const MarketHome({
    required this.market,
    required this.currency,
    required this.mode,
    required this.stopped,
    required this.halted,
    required this.value,
    required this.cash,
    required this.changePct,
    required this.ordersWaiting,
    required this.lastRun,
  });

  factory MarketHome.fromJson(Map<String, dynamic> j) => MarketHome(
        market: j['market'] as String,
        currency: j['currency'] as String,
        mode: j['mode'] as String,
        stopped: j['stopped'] as bool,
        halted: j['halted'] as bool,
        value: (j['value'] as num).toDouble(),
        cash: (j['cash'] as num).toDouble(),
        changePct: (j['change_pct'] as num).toDouble(),
        ordersWaiting: j['orders_waiting'] as int,
        lastRun: LastRun.fromJson(j['last_run'] as Map<String, dynamic>),
      );

  final String market;
  final String currency;
  final String mode;
  final bool stopped;
  final bool halted;
  final double value;
  final double cash;
  final double changePct;
  final int ordersWaiting;
  final LastRun lastRun;

  bool get paper => mode == 'paper';
}

class NewsItem {
  const NewsItem({required this.headline});

  factory NewsItem.fromJson(Map<String, dynamic> j) => NewsItem(headline: j['headline'] as String);

  final String headline;
}

class Order {
  const Order({
    required this.id,
    required this.market,
    required this.currency,
    required this.tradeDate,
    required this.symbol,
    required this.side,
    required this.suggestedQty,
    required this.lastClose,
    required this.lowBalance,
    required this.available,
    required this.oneShareCost,
    required this.state,
    required this.filledQty,
    required this.filledPrice,
    required this.newsResult,
    required this.needsConfirm,
    this.reason,
    this.newsReason,
    this.news = const [],
    this.newsChecked,
  });

  factory Order.fromJson(Map<String, dynamic> j) => Order(
        id: j['id'] as String,
        market: j['market'] as String,
        currency: j['currency'] as String,
        tradeDate: j['trade_date'] as String,
        symbol: j['symbol'] as String,
        side: j['side'] as String,
        suggestedQty: j['suggested_qty'] as num,
        lastClose: (j['last_close'] as num).toDouble(),
        lowBalance: j['low_balance'] as bool,
        available: (j['available'] as num?)?.toDouble(),
        oneShareCost: (j['one_share_cost'] as num?)?.toDouble(),
        state: j['state'] as String,
        filledQty: j['filled_qty'] as num,
        filledPrice: (j['filled_price'] as num?)?.toDouble(),
        newsResult: j['news_result'] as String,
        needsConfirm: j['needs_confirm'] as bool,
        // The detail answer has these three. The list answer does not.
        reason: j['reason'] as String?,
        newsReason: j['news_reason'] as String?,
        news: [for (final n in (j['news'] as List<dynamic>? ?? const [])) NewsItem.fromJson(n as Map<String, dynamic>)],
        newsChecked: j['news_checked'] as bool?,
      );

  final String id;
  final String market;
  final String currency;
  final String tradeDate;
  final String symbol;
  final String side;
  final num suggestedQty;
  final double lastClose;
  final bool lowBalance;
  final double? available;
  final double? oneShareCost;
  final String state;
  final num filledQty;
  final double? filledPrice;
  final String newsResult;
  final bool needsConfirm;
  final String? reason;
  final String? newsReason;
  final List<NewsItem> news;

  /// Only the detail answer has it. A missing value counts as not checked (the safer reading).
  final bool? newsChecked;

  bool get isBuy => side == 'BUY';
  bool get blocked => newsResult == 'block';

  /// A buy whose news was not checked must say so. A sell is never held back by news, so it says nothing.
  bool get newsNotChecked => isBuy && newsChecked != true;

  /// The client can answer it: waiting, not blocked by news, and not sent by the bot itself.
  bool get canAnswer => state == 'waiting' && needsConfirm && !blocked;
}

class Position {
  const Position({required this.market, required this.symbol});

  factory Position.fromJson(Map<String, dynamic> j) => Position(market: j['market'] as String, symbol: j['symbol'] as String);

  final String market;
  final String symbol;
}
