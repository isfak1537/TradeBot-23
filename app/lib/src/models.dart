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

/// One headline. On an order it has the headline and maybe its link. In the news list it has everything.
class NewsItem {
  const NewsItem({required this.headline, this.market, this.symbol, this.event, this.direction, this.url, this.published});

  factory NewsItem.fromJson(Map<String, dynamic> j) => NewsItem(
        headline: j['headline'] as String,
        market: j['market'] as String?,
        symbol: j['symbol'] as String?,
        event: j['event'] as String?,
        direction: j['direction'] as String?,
        url: j['url'] as String?,
        published: j['published'] as String?,
      );

  final String headline;
  final String? market;

  /// null: news about the whole market.
  final String? symbol;
  final String? event;
  final String? direction;
  final String? url;
  final String? published;
}

/// Claude's opinion on one order. For the client to read only. The app never uses it for anything else.
class ClaudeSuggestion {
  const ClaudeSuggestion({required this.stance, required this.text, required this.urls});

  factory ClaudeSuggestion.fromJson(Map<String, dynamic> j) => ClaudeSuggestion(
        stance: j['stance'] as String,
        text: j['text'] as String,
        urls: [for (final u in (j['urls'] as List<dynamic>? ?? const [])) u as String],
      );

  final String stance; // caution, neutral or favourable
  final String text;
  final List<String> urls;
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
    this.suggestion,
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
        suggestion: j['claude_suggestion'] == null ? null : ClaudeSuggestion.fromJson(j['claude_suggestion'] as Map<String, dynamic>),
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
  final ClaudeSuggestion? suggestion;

  bool get isBuy => side == 'BUY';

  /// Crypto: a fraction of a coin, and `one_share_cost` is the smallest order, not the price of one coin.
  bool get isCoin => market == 'binance';

  /// About what the order costs (buy) or brings (sell). Shares include the fee the server reported for one share;
  /// for a coin the server gives no fee, so it is quantity times price.
  double get guide => suggestedQty * (isBuy && !isCoin ? (oneShareCost ?? lastClose) : lastClose).toDouble();
  bool get blocked => newsResult == 'block';

  /// A buy whose news was not checked must say so. A sell is never held back by news, so it says nothing.
  bool get newsNotChecked => isBuy && newsChecked != true;

  /// The client can answer it: waiting, not blocked by news, and not sent by the bot itself.
  bool get canAnswer => state == 'waiting' && needsConfirm && !blocked;
}

class Position {
  const Position({
    required this.market,
    required this.currency,
    required this.symbol,
    required this.qty,
    required this.avgPrice,
    required this.lastClose,
    required this.boughtOn,
    required this.profit,
    required this.sellSignal,
  });

  bool get isCoin => market == 'binance';

  factory Position.fromJson(Map<String, dynamic> j) => Position(
        market: j['market'] as String,
        currency: j['currency'] as String,
        symbol: j['symbol'] as String,
        qty: j['qty'] as num,
        avgPrice: (j['avg_price'] as num).toDouble(),
        lastClose: (j['last_close'] as num).toDouble(),
        boughtOn: j['bought_on'] as String,
        profit: (j['profit'] as num).toDouble(),
        sellSignal: j['sell_signal'] as bool,
      );

  final String market;
  final String currency;
  final String symbol;
  final num qty;
  final double avgPrice;
  final double lastClose;
  final String boughtOn;

  /// Before fees, from the server.
  final double profit;
  final bool sellSignal;
}

/// The answer to Stop.
class StopResult {
  const StopResult({required this.market, required this.stopped, required this.undoUntil});

  factory StopResult.fromJson(Map<String, dynamic> j) =>
      StopResult(market: j['market'] as String, stopped: j['stopped'] as bool, undoUntil: j['undo_until'] as String?);

  final String market;
  final bool stopped;
  final String? undoUntil;
}

class SafetyCheck {
  const SafetyCheck({required this.id, required this.ok});

  factory SafetyCheck.fromJson(Map<String, dynamic> j) => SafetyCheck(id: j['id'] as String, ok: j['ok'] as bool);

  final String id;
  final bool ok;
}

/// Limits and mode, read only. The capital limit is the one number the client may change.
class Safety {
  const Safety({
    required this.market,
    required this.currency,
    required this.mode,
    required this.requestedMode,
    required this.maxCapital,
    required this.capitalUsed,
    required this.dailyLossLimitPct,
    required this.totalLossLimitPct,
    required this.stopValue,
    required this.paperDays,
    required this.paperDaysRequired,
    required this.checks,
  });

  factory Safety.fromJson(Map<String, dynamic> j) => Safety(
        market: j['market'] as String,
        currency: j['currency'] as String,
        mode: j['mode'] as String,
        requestedMode: j['requested_mode'] as String,
        maxCapital: (j['max_capital'] as num?)?.toDouble(),
        capitalUsed: (j['capital_used'] as num).toDouble(),
        dailyLossLimitPct: (j['daily_loss_limit_pct'] as num).toDouble(),
        totalLossLimitPct: (j['total_loss_limit_pct'] as num).toDouble(),
        stopValue: (j['stop_value'] as num?)?.toDouble(),
        paperDays: j['paper_days'] as int,
        paperDaysRequired: j['paper_days_required'] as int,
        checks: [for (final c in j['checks'] as List<dynamic>) SafetyCheck.fromJson(c as Map<String, dynamic>)],
      );

  final String market;
  final String currency;
  final String mode;
  final String requestedMode;
  final double? maxCapital;
  final double capitalUsed;
  final double dailyLossLimitPct;
  final double totalLossLimitPct;
  final double? stopValue;
  final int paperDays;
  final int paperDaysRequired;
  final List<SafetyCheck> checks;

  int get checksOk => checks.where((c) => c.ok).length;
}

class CapitalLimitResult {
  const CapitalLimitResult({required this.market, required this.currency, required this.maxCapital});

  factory CapitalLimitResult.fromJson(Map<String, dynamic> j) => CapitalLimitResult(
        market: j['market'] as String,
        currency: j['currency'] as String,
        maxCapital: (j['max_capital'] as num).toDouble(),
      );

  final String market;
  final String currency;
  final double maxCapital;
}

class CurvePoint {
  const CurvePoint({required this.date, required this.withNews, required this.withoutNews});

  factory CurvePoint.fromJson(Map<String, dynamic> j) => CurvePoint(
        date: j['date'] as String,
        withNews: (j['with_news'] as num).toDouble(),
        withoutNews: (j['without_news'] as num).toDouble(),
      );

  final String date;
  final double withNews;
  final double withoutNews;
}

class Results {
  const Results({
    required this.market,
    required this.currency,
    required this.mode,
    required this.startValue,
    required this.value,
    required this.changePct,
    required this.trades,
    required this.wins,
    required this.maxDrawdownPct,
    required this.paperDays,
    required this.paperDaysRequired,
    required this.backtestPassed,
    required this.curve,
  });

  factory Results.fromJson(Map<String, dynamic> j) => Results(
        market: j['market'] as String,
        currency: j['currency'] as String,
        mode: j['mode'] as String,
        startValue: (j['start_value'] as num).toDouble(),
        value: (j['value'] as num).toDouble(),
        changePct: (j['change_pct'] as num).toDouble(),
        trades: j['trades'] as int,
        wins: j['wins'] as int,
        maxDrawdownPct: (j['max_drawdown_pct'] as num).toDouble(),
        paperDays: j['paper_days'] as int,
        paperDaysRequired: j['paper_days_required'] as int,
        backtestPassed: j['backtest_passed'] as bool,
        curve: [for (final c in j['curve'] as List<dynamic>) CurvePoint.fromJson(c as Map<String, dynamic>)],
      );

  final String market;
  final String currency;
  final String mode;
  final double startValue;
  final double value;
  final double changePct;
  final int trades;
  final int wins;
  final double maxDrawdownPct;
  final int paperDays;
  final int paperDaysRequired;
  final bool backtestPassed;
  final List<CurvePoint> curve;
}
