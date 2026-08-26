"""
Step 1 + Step 2: Verify Kalshi market ticker, then pull candlestick and trade history.

Usage:
    python src/fetch_kalshi.py --game_id fsu_stanford_2025_10_18

Step 1: Hits the market endpoint with the ticker from games.yaml.
        If confirmed, updates games.yaml source field to "API-confirmed".
        If 404, falls back to series search by series ticker.
Step 2: Pulls 1-minute candlesticks for a window spanning game day ±3 hours.
Step 3: Pulls tick-level trades for ±10 minutes around each injury event.

NOTE: Kalshi does not publicly document historical data retention depth.
      Missing data for Oct 2025 is a valid, expected outcome — it will be
      logged loudly rather than silently returning partial results.
"""
import argparse
import datetime as dt
import json
import logging
import os
import sys

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import get_game, data_dir
import kalshi_client as kc

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GAMES_YAML = os.path.join(_REPO_ROOT, "config", "games.yaml")

# Window around game for candlestick pull (hours before/after game date midnight UTC)
CANDLE_WINDOW_HOURS_BEFORE = 5
CANDLE_WINDOW_HOURS_AFTER = 3

# Window around each injury event for trade-level pull (minutes each side)
TRADE_WINDOW_MINUTES = 10


def _save_raw(filename: str, data: object) -> str:
    """Save data as JSON to data/raw/kalshi/. Never overwrites — raises if exists."""
    out_dir = data_dir("raw", "kalshi")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, filename)
    if os.path.exists(path):
        raise FileExistsError(
            f"Raw file already exists: {path}\n"
            "Raw data is immutable. Delete manually or use a new timestamped name."
        )
    with open(path, "w") as fh:
        json.dump(data, fh, indent=2)
    log.info("Saved raw data -> %s", path)
    return path


def step1_verify_ticker(game: dict) -> dict:
    """
    Verify the market ticker resolves to the expected game.
    Returns the confirmed market dict.
    Updates games.yaml kalshi_ticker_source if confirmed.
    """
    ticker = game["kalshi_market_ticker"]
    series = game["kalshi_series_ticker"]
    log.info("Step 1: Verifying ticker %s ...", ticker)

    market = None
    try:
        market = kc.get_market(ticker)
        log.info("Ticker resolved: title=%s", market.get("title") or market.get("market", {}).get("title"))
    except Exception as exc:
        log.warning("Primary ticker lookup failed (%s). Falling back to series search.", exc)

    if market is None:
        log.info("Searching series %s for matching market ...", series)
        markets = kc.search_markets(series_ticker=series)
        date_str = game["date"]  # "2025-10-18"
        away = game["away_team"].lower()
        home = game["home_team"].lower()
        for m in markets:
            title = (m.get("title") or "").lower()
            if date_str in (m.get("open_time") or "") and (away in title or home in title):
                market = m
                log.info("Found via search: %s", m.get("ticker"))
                break
        if market is None:
            log.error(
                "TICKER UNRESOLVABLE: Could not find a Kalshi market for %s vs %s on %s. "
                "Manual investigation required — check kalshi.com market browser.",
                game["away_team"], game["home_team"], game["date"],
            )
            return {}

    # Confirm the resolved market matches our game
    resolved_ticker = market.get("ticker") or market.get("market", {}).get("ticker", "")
    if resolved_ticker:
        _update_ticker_source(game["id"], resolved_ticker)

    return market


def _update_ticker_source(game_id: str, confirmed_ticker: str):
    """Mark kalshi_ticker_source as API-confirmed in games.yaml."""
    with open(_GAMES_YAML) as fh:
        cfg = yaml.safe_load(fh)
    for g in cfg["games"]:
        if g["id"] == game_id:
            g["kalshi_ticker_source"] = "API-confirmed"
            g["kalshi_market_ticker"] = confirmed_ticker
            break
    with open(_GAMES_YAML, "w") as fh:
        yaml.dump(cfg, fh, default_flow_style=False, sort_keys=False)
    log.info("games.yaml updated: kalshi_ticker_source -> API-confirmed, ticker -> %s", confirmed_ticker)


def step2_pull_candlesticks(game: dict) -> str:
    """Pull 1-minute candlesticks for the full game window. Returns saved file path."""
    game_date = dt.datetime.strptime(game["date"], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc)
    # Game was in PDT (UTC-7), kickoff was evening. Pull from noon UTC to midnight+3h UTC.
    start_ts = int((game_date + dt.timedelta(hours=12)).timestamp())
    # The game ended past midnight UTC (see tweet times ~05:58Z on Oct 19)
    end_ts = int((game_date + dt.timedelta(hours=30)).timestamp())  # noon next day

    log.info(
        "Step 2: Pulling candlesticks from %s to %s ...",
        dt.datetime.utcfromtimestamp(start_ts).isoformat(),
        dt.datetime.utcfromtimestamp(end_ts).isoformat(),
    )

    candles = kc.get_candlesticks(
        series_ticker=game["kalshi_series_ticker"],
        market_ticker=game["kalshi_market_ticker"],
        start_ts=start_ts,
        end_ts=end_ts,
        period_interval=1,
    )

    if not candles:
        log.error(
            "CANDLESTICK DATA MISSING: Kalshi returned 0 candles for %s in window %s–%s. "
            "Possible causes: (1) market did not exist / was not active on this date, "
            "(2) Kalshi historical retention does not extend to Oct 2025, "
            "(3) ticker is still unconfirmed. Cannot proceed with event study without data.",
            game["kalshi_market_ticker"],
            dt.datetime.utcfromtimestamp(start_ts).isoformat(),
            dt.datetime.utcfromtimestamp(end_ts).isoformat(),
        )
    else:
        log.info("Received %d candles.", len(candles))

    payload = {
        "game_id": game["id"],
        "market_ticker": game["kalshi_market_ticker"],
        "start_ts": start_ts,
        "end_ts": end_ts,
        "period_interval_minutes": 1,
        "candle_count": len(candles),
        "candlesticks": candles,
    }
    return _save_raw(f"{game['id']}_candlesticks_1m.json", payload)


def step3_pull_trades(game: dict) -> list[str]:
    """Pull tick-level trades for ±10 min around each injury event. Returns saved file paths."""
    saved = []
    for event in game.get("injury_events", []):
        event_id = event["id"]
        wallclock_ts = event.get("wallclock_ts")
        if not wallclock_ts:
            log.warning(
                "Event %s has no wallclock_ts — skipping trade pull for this event.", event_id
            )
            continue

        event_dt = dt.datetime.fromisoformat(wallclock_ts.replace("Z", "+00:00"))
        min_ts = int((event_dt - dt.timedelta(minutes=TRADE_WINDOW_MINUTES)).timestamp())
        max_ts = int((event_dt + dt.timedelta(minutes=TRADE_WINDOW_MINUTES)).timestamp())

        log.info(
            "Step 3: Pulling trades for event %s (%s ± %dm) ...",
            event_id, wallclock_ts, TRADE_WINDOW_MINUTES,
        )

        trades = kc.get_trades(
            ticker=game["kalshi_market_ticker"],
            min_ts=min_ts,
            max_ts=max_ts,
            limit=1000,
        )

        if not trades:
            log.error(
                "TRADE DATA MISSING: 0 trades returned for event %s in window %s–%s. "
                "This may mean no trades occurred, data retention gap, or ticker mismatch.",
                event_id,
                dt.datetime.utcfromtimestamp(min_ts).isoformat(),
                dt.datetime.utcfromtimestamp(max_ts).isoformat(),
            )
        else:
            log.info("Received %d trades for event %s.", len(trades), event_id)

        payload = {
            "game_id": game["id"],
            "event_id": event_id,
            "market_ticker": game["kalshi_market_ticker"],
            "window_minutes": TRADE_WINDOW_MINUTES,
            "event_wallclock_ts": wallclock_ts,
            "min_ts": min_ts,
            "max_ts": max_ts,
            "trade_count": len(trades),
            "trades": trades,
        }
        fname = f"{game['id']}_trades_{event_id}.json"
        saved.append(_save_raw(fname, payload))

    return saved


def main():
    parser = argparse.ArgumentParser(description="Fetch Kalshi data for a game.")
    parser.add_argument("--game_id", required=True, help="Game id from config/games.yaml")
    args = parser.parse_args()

    game = get_game(args.game_id)
    log.info("Game: %s vs %s on %s", game["away_team"], game["home_team"], game["date"])

    market = step1_verify_ticker(game)
    if not market:
        log.error("Aborting: ticker verification failed.")
        sys.exit(1)

    # Reload game in case ticker was updated
    game = get_game(args.game_id)

    step2_pull_candlesticks(game)
    step3_pull_trades(game)

    log.info("Done. Check data/raw/kalshi/ for output files.")


if __name__ == "__main__":
    main()
