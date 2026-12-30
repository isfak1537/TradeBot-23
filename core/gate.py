from core.strategy import is_practice

MODES = ("off", "paper", "alert", "live")
# In alert mode a person places orders with real money, so these checks apply there too.
ALERT_CHECKS = ("backtest passed", "paper run", "client approval", "limits armed")
PRACTICE = "a practice strategy never counts"


def paper_days(cfg, records, h):
    """Counted days on fake money. None count while paper_confirm is on (a rehearsal), nor while the paper book was made
    with it on and it is off now: the next paper run starts a new book."""
    state = records.get_state(cfg["name"]) or {}
    if cfg.get("paper_confirm") or state.get("confirm"):
        return 0
    return records.paper_day_count(cfg["name"], h)


def live_checks(cfg, appr, records, strategy, h, plugin):
    rep = records.latest_report(cfg["name"], strategy)
    checks = []
    practice = is_practice(strategy)
    if practice:
        checks.append(("backtest passed", False, PRACTICE))
    elif rep is None:
        checks.append(("backtest passed", False, "no backtest report"))
    elif rep["strategy_hash"] != h:
        checks.append(("backtest passed", False, "strategy code changed since the last backtest"))
    else:
        checks.append(("backtest passed", rep["passed"], f"report of {rep['created']}: {'PASS' if rep['passed'] else 'FAIL'}"))
    need = int(appr.get("paper_days_required", 20))
    have = 0 if practice else paper_days(cfg, records, h)
    checks.append(("paper run", have >= need, f"{have} of {need} days"))
    limit = records.capital_limit(cfg["name"])
    ok = appr.get("client_approved") is True and limit is not None and limit > 0
    missing = [] if appr.get("client_approved") is True else ["client_approved is not set"]
    if limit is None:
        missing.append(f"no capital limit: run python run.py limit {cfg['name']} <amount>")
        if appr.get("max_capital"):
            missing.append("max_capital in approvals.json is no longer read")
    checks.append(("client approval", ok, "approved with a capital limit" if ok else "; ".join(missing)))
    checks.append(("legal opinion", appr.get("legal_ok") is True, "legal_ok is set" if appr.get("legal_ok") is True else "legal_ok not set"))
    ok, why = plugin.live_ready()
    checks.append(("order route and keys", ok, why))
    ok = 0 < cfg.get("kill_drawdown", 0) < 1 and 0 < cfg.get("daily_loss_limit", 0) < 1 and cfg.get("max_positions", 0) > 0 and 0 < cfg.get("slot", 0) <= 1
    checks.append(("limits armed", ok, "kill switch, daily loss limit, position limits set" if ok else "a limit is missing"))
    return checks


def resolve_mode(cfg, appr, records, strategy, h, plugin):
    requested = cfg.get("mode", "off")
    if requested not in MODES:
        raise SystemExit(f"mode must be one of {MODES}, got '{requested}'")
    if requested in ("off", "paper"):
        return requested, []
    if requested == "alert" and not plugin.supports_alert:
        return "paper", [("alert mode", False, "this market has no alert mode")]
    fails = [c for c in live_checks(cfg, appr, records, strategy, h, plugin) if not c[1]]
    alert_fails = [c for c in fails if c[0] in ALERT_CHECKS]
    if requested == "alert":
        return ("paper", alert_fails) if alert_fails else ("alert", [])
    if not fails:
        return "live", []
    return ("alert" if plugin.supports_alert and not alert_fails else "paper"), fails
