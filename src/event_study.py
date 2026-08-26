"""
Event study: core analysis for H0-1 (latency) and H0-2 (net edge after fees).

Usage:
    python src/event_study.py --game_id fsu_stanford_2025_10_18

Inputs (must already exist in data/):
    data/raw/kalshi/{game_id}_candlesticks_1m.json
    data/processed/{game_id}_confound_check.json   (optional; flags events)

Outputs:
    data/processed/{game_id}_event_study.json     (machine-readable results)
    data/processed/{game_id}_event_study_report.txt  (human-readable summary)

Per-event outputs:
    - Price series in ±10-minute window (YES mid-price)
    - Baseline control window stats (normal price noise floor)
    - Time-to-X% of total reprice (50%, 90%) — the "time delta" for H0-1
    - Whether price move exceeds baseline noise (t-test vs. control window)
    - Net-of-fee round-trip P&L for a hypothetical taker trade — input for H0-2
    - Explicit REJECT / FAIL TO REJECT for both H0-1 and H0-2 with supporting numbers
"""
import argparse
import datetime as dt
import json
import logging
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import get_game, data_dir
from fee_model import taker_fee_per_contract, net_pnl

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

# Event study parameters
EVENT_WINDOW_MINUTES = 10        # ±10 min around injury
BASELINE_OFFSET_MINUTES = 60     # baseline window starts N min before event window
BASELINE_DURATION_MINUTES = 20   # baseline window length
REPRICE_THRESHOLDS = [0.50, 0.90]  # fraction of total move for time-to-X% calc

# H0-2: significance margin — net P&L must exceed this (per contract) to reject
NET_EDGE_MINIMUM_DOLLARS = 0.02  # $0.02/contract minimum "comfortable margin" above zero


def _load_candlesticks(game_id: str) -> pd.DataFrame | None:
    path = os.path.join(data_dir("raw", "kalshi"), f"{game_id}_candlesticks_1m.json")
    if not os.path.exists(path):
        log.error(
            "Candlestick file not found: %s\n"
            "Run fetch_kalshi.py --game_id %s first.",
            path, game_id,
        )
        return None
    with open(path) as fh:
        raw = json.load(fh)

    candles = raw.get("candlesticks", [])
    if not candles:
        log.error(
            "CANDLESTICK DATA EMPTY: %s contains 0 candles. "
            "Event study cannot proceed — see fetch_kalshi.py log for data-availability notes.",
            path,
        )
        return None

    rows = []
    for c in candles:
        # Kalshi candle fields: end_period_ts (unix s), yes_bid, yes_ask, yes_price (last trade)
        ts = c.get("end_period_ts") or c.get("ts")
        yes_ask = c.get("yes_ask") or c.get("close")  # price in cents (0-100)
        yes_bid = c.get("yes_bid")
        open_price = c.get("open")
        close_price = c.get("close")
        volume = c.get("volume", 0)
        rows.append({
            "ts": dt.datetime.utcfromtimestamp(ts).replace(tzinfo=dt.timezone.utc),
            "yes_ask_cents": yes_ask,
            "yes_bid_cents": yes_bid,
            "open_cents": open_price,
            "close_cents": close_price,
            "volume": volume,
        })

    df = pd.DataFrame(rows).sort_values("ts").reset_index(drop=True)
    # Mid-price in [0,1] scale — primary series for analysis
    if "yes_ask_cents" in df and "yes_bid_cents" in df and df["yes_bid_cents"].notna().any():
        df["mid_price"] = ((df["yes_ask_cents"] + df["yes_bid_cents"]) / 2) / 100
    elif "close_cents" in df:
        df["mid_price"] = df["close_cents"] / 100
    else:
        log.error("Cannot derive mid_price from candle fields: %s", df.columns.tolist())
        return None

    log.info("Loaded %d candles. Price range: %.3f – %.3f", len(df), df["mid_price"].min(), df["mid_price"].max())
    return df


def _load_confound_check(game_id: str) -> dict:
    path = os.path.join(data_dir("processed"), f"{game_id}_confound_check.json")
    if not os.path.exists(path):
        log.warning("No confound check file found at %s — proceeding without confound flags.", path)
        return {}
    with open(path) as fh:
        data = json.load(fh)
    return {e["event_id"]: e for e in data.get("events", [])}


def _slice_window(df: pd.DataFrame, center_ts: dt.datetime, minutes: int) -> pd.DataFrame:
    lo = center_ts - dt.timedelta(minutes=minutes)
    hi = center_ts + dt.timedelta(minutes=minutes)
    return df[(df["ts"] >= lo) & (df["ts"] <= hi)].copy()


def _baseline_window(df: pd.DataFrame, event_ts: dt.datetime) -> pd.DataFrame:
    lo = event_ts - dt.timedelta(minutes=EVENT_WINDOW_MINUTES + BASELINE_OFFSET_MINUTES + BASELINE_DURATION_MINUTES)
    hi = event_ts - dt.timedelta(minutes=EVENT_WINDOW_MINUTES + BASELINE_OFFSET_MINUTES)
    bl = df[(df["ts"] >= lo) & (df["ts"] <= hi)].copy()
    if len(bl) < 3:
        log.warning(
            "Baseline window has only %d candles — noise estimate will be unreliable. "
            "Adjust BASELINE_OFFSET_MINUTES or check data coverage.", len(bl)
        )
    return bl


def _time_to_reprice_fraction(
    window: pd.DataFrame,
    event_ts: dt.datetime,
    total_move: float,
    threshold: float,
) -> float | None:
    """
    Return minutes after event_ts when cumulative price move first reaches
    `threshold` fraction of `total_move`. Returns None if threshold not reached.
    """
    if abs(total_move) < 1e-6:
        return None
    target = threshold * total_move
    pre_price = window[window["ts"] <= event_ts]["mid_price"]
    if pre_price.empty:
        return None
    pre_price_val = pre_price.iloc[-1]
    post = window[window["ts"] > event_ts].copy()
    post["cumulative_move"] = post["mid_price"] - pre_price_val
    crossed = post[abs(post["cumulative_move"]) >= abs(target)]
    if crossed.empty:
        return None
    first_cross_ts = crossed.iloc[0]["ts"]
    return (first_cross_ts - event_ts).total_seconds() / 60


def analyze_event(
    game: dict,
    event: dict,
    df: pd.DataFrame,
    confound_info: dict,
) -> dict:
    event_id = event["id"]
    wallclock_ts = event.get("wallclock_ts")
    if not wallclock_ts:
        return {"event_id": event_id, "error": "wallclock_ts not set"}

    event_ts = dt.datetime.fromisoformat(wallclock_ts.replace("Z", "+00:00"))
    confound_status = confound_info.get(event_id, {}).get("status", "UNKNOWN")

    window = _slice_window(df, event_ts, EVENT_WINDOW_MINUTES)
    baseline = _baseline_window(df, event_ts)

    if window.empty:
        log.error(
            "EVENT WINDOW EMPTY for %s: no candles within ±%dm of %s. "
            "Check data coverage — candlestick data may not span this time range.",
            event_id, EVENT_WINDOW_MINUTES, wallclock_ts,
        )
        return {
            "event_id": event_id,
            "error": "no candle data in event window",
            "confound_status": confound_status,
        }

    # --- Price series ---
    pre = window[window["ts"] <= event_ts]["mid_price"]
    post = window[window["ts"] > event_ts]["mid_price"]

    pre_price = float(pre.iloc[-1]) if not pre.empty else float(window["mid_price"].iloc[0])
    post_price_final = float(post.iloc[-1]) if not post.empty else pre_price
    total_move = post_price_final - pre_price

    # --- Baseline noise ---
    baseline_std = float(baseline["mid_price"].diff().std()) if len(baseline) >= 3 else None
    baseline_mean_abs_1m_move = float(baseline["mid_price"].diff().abs().mean()) if len(baseline) >= 2 else None

    # --- Time to reprice ---
    reprice_times = {}
    for thresh in REPRICE_THRESHOLDS:
        t = _time_to_reprice_fraction(window, event_ts, total_move, thresh)
        reprice_times[f"minutes_to_{int(thresh*100)}pct"] = t

    # --- H0-1: Statistical test vs. baseline ---
    # Compare max |move| in event window post-injury to baseline 1-min move distribution
    h0_1_verdict = "INSUFFICIENT DATA"
    h0_1_details = {}
    if not post.empty and baseline_std is not None and baseline_std > 0:
        post_max_move = float(post.max() - pre_price) if total_move > 0 else float(pre_price - post.min())
        # One-sample z-test: is post-event move distinguishable from baseline noise?
        z_score = post_max_move / baseline_std
        # Two-tailed p-value approximation
        p_value = 2 * (1 - stats.norm.cdf(abs(z_score)))
        reject_h0_1 = p_value < 0.05 and abs(total_move) > (2 * (baseline_std or 0))
        h0_1_verdict = "REJECT H0-1" if reject_h0_1 else "FAIL TO REJECT H0-1"
        h0_1_details = {
            "pre_price": pre_price,
            "post_price_final": post_price_final,
            "total_move": total_move,
            "baseline_std_1m": baseline_std,
            "baseline_mean_abs_1m_move": baseline_mean_abs_1m_move,
            "post_max_move_vs_pre": post_max_move,
            "z_score": z_score,
            "p_value": p_value,
            "note": "z-test assumes baseline 1-min changes are approx. normal; low candle count weakens this",
        }
    elif post.empty:
        h0_1_details = {"note": "no post-event candles in window; cannot test"}
    else:
        h0_1_details = {"note": "baseline std unavailable; cannot compute z-score"}

    # --- H0-2: Net P&L after fees ---
    h0_2_verdict = "INSUFFICIENT DATA"
    h0_2_details = {}
    if not post.empty and abs(total_move) > 1e-4:
        # Hypothetical taker trade: enter YES at post-event ask (pre_price + small slippage),
        # exit at post-reprice bid (post_price_final - small slippage).
        # Use mid-prices as proxies (conservative — real spread would reduce P&L further).
        enter_price = min(pre_price + 0.01, 0.99)  # 1¢ slippage assumption
        exit_price = min(max(post_price_final - 0.01, 0.01), 0.99)
        side = "yes" if total_move > 0 else "no"
        if side == "no":
            enter_price = max(pre_price - 0.01, 0.01)
            exit_price = max(post_price_final + 0.01, 0.01)

        net = net_pnl(enter_price, exit_price, contracts=1, side=side)
        fee_enter = taker_fee_per_contract(enter_price)
        fee_exit = taker_fee_per_contract(exit_price)
        gross = (exit_price - enter_price) if side == "yes" else ((1 - exit_price) - (1 - enter_price))

        reject_h0_2 = net > NET_EDGE_MINIMUM_DOLLARS
        h0_2_verdict = "REJECT H0-2" if reject_h0_2 else "FAIL TO REJECT H0-2"
        h0_2_details = {
            "hypothetical_side": side,
            "enter_price": enter_price,
            "exit_price": exit_price,
            "gross_pnl_per_contract": gross,
            "fee_enter_per_contract": fee_enter,
            "fee_exit_per_contract": fee_exit,
            "total_fee_per_contract": fee_enter + fee_exit,
            "net_pnl_per_contract": net,
            "minimum_edge_threshold": NET_EDGE_MINIMUM_DOLLARS,
            "note": (
                "1¢ slippage assumed on each leg; mid-price used as proxy for bid/ask. "
                "Real spread would reduce net P&L. Scaling by contracts is linear."
            ),
        }

    result = {
        "event_id": event_id,
        "player": event.get("player"),
        "wallclock_ts": wallclock_ts,
        "confound_status": confound_status,
        "window_candle_count": len(window),
        "baseline_candle_count": len(baseline),
        "price_series": window[["ts", "mid_price"]].assign(
            ts=window["ts"].dt.isoformat()
        ).to_dict(orient="records") if not window.empty else [],
        "reprice_times": reprice_times,
        "h0_1_verdict": h0_1_verdict,
        "h0_1_details": h0_1_details,
        "h0_2_verdict": h0_2_verdict,
        "h0_2_details": h0_2_details,
    }

    log.info(
        "Event %s [%s]: move=%.3f  H0-1=%s  H0-2=%s",
        event_id, confound_status, total_move, h0_1_verdict, h0_2_verdict,
    )
    return result


def _write_text_report(game: dict, results: list[dict], out_path: str):
    lines = [
        "=" * 70,
        f"EVENT STUDY REPORT: {game['away_team']} @ {game['home_team']}",
        f"Game date: {game['date']}",
        f"Kalshi market: {game['kalshi_market_ticker']}",
        "=" * 70,
        "",
    ]
    for r in results:
        lines += [
            f"EVENT: {r['event_id']}",
            f"  Player:          {r.get('player')}",
            f"  Wallclock (UTC): {r.get('wallclock_ts')}",
            f"  Confound status: {r.get('confound_status')}",
            "",
        ]
        if "error" in r:
            lines.append(f"  ERROR: {r['error']}")
            lines.append("")
            continue

        d1 = r.get("h0_1_details", {})
        lines += [
            f"  H0-1 (no latency): {r['h0_1_verdict']}",
            f"    Pre-event price:     {d1.get('pre_price', 'n/a'):.4f}" if isinstance(d1.get('pre_price'), float) else "    Pre-event price:     n/a",
            f"    Post-event price:    {d1.get('post_price_final', 'n/a'):.4f}" if isinstance(d1.get('post_price_final'), float) else "    Post-event price:    n/a",
            f"    Total move:          {d1.get('total_move', 'n/a'):.4f}" if isinstance(d1.get('total_move'), float) else "    Total move:          n/a",
            f"    Baseline 1m std:     {d1.get('baseline_std_1m', 'n/a'):.4f}" if isinstance(d1.get('baseline_std_1m'), float) else "    Baseline 1m std:     n/a",
            f"    Z-score:             {d1.get('z_score', 'n/a'):.2f}" if isinstance(d1.get('z_score'), float) else "    Z-score:             n/a",
            f"    p-value:             {d1.get('p_value', 'n/a'):.4f}" if isinstance(d1.get('p_value'), float) else "    p-value:             n/a",
        ]
        for k, v in r.get("reprice_times", {}).items():
            lines.append(f"    {k}: {v:.1f} min" if v is not None else f"    {k}: not reached")
        lines.append("")

        d2 = r.get("h0_2_details", {})
        lines += [
            f"  H0-2 (no net edge): {r['h0_2_verdict']}",
            f"    Hypothetical side:   {d2.get('hypothetical_side', 'n/a')}",
            f"    Enter price:         {d2.get('enter_price', 'n/a'):.4f}" if isinstance(d2.get('enter_price'), float) else "    Enter price:         n/a",
            f"    Exit price:          {d2.get('exit_price', 'n/a'):.4f}" if isinstance(d2.get('exit_price'), float) else "    Exit price:          n/a",
            f"    Gross P&L/contract:  ${d2.get('gross_pnl_per_contract', 0):.4f}" if isinstance(d2.get('gross_pnl_per_contract'), float) else "    Gross P&L/contract:  n/a",
            f"    Total fees/contract: ${d2.get('total_fee_per_contract', 0):.4f}" if isinstance(d2.get('total_fee_per_contract'), float) else "    Total fees/contract: n/a",
            f"    Net P&L/contract:    ${d2.get('net_pnl_per_contract', 0):.4f}" if isinstance(d2.get('net_pnl_per_contract'), float) else "    Net P&L/contract:    n/a",
            f"    Min edge threshold:  ${r.get('h0_2_details', {}).get('minimum_edge_threshold', NET_EDGE_MINIMUM_DOLLARS):.4f}",
            "",
        ]
        if d2.get("note"):
            lines.append(f"    Note: {d2['note']}")
        lines.append("")
        lines.append("-" * 70)
        lines.append("")

    with open(out_path, "w") as fh:
        fh.write("\n".join(lines))
    log.info("Text report saved -> %s", out_path)


def main():
    parser = argparse.ArgumentParser(description="Run event study analysis.")
    parser.add_argument("--game_id", required=True)
    args = parser.parse_args()

    game = get_game(args.game_id)
    df = _load_candlesticks(args.game_id)
    if df is None:
        log.error("Cannot run event study without candlestick data.")
        sys.exit(1)

    confound_info = _load_confound_check(args.game_id)

    results = []
    for event in game.get("injury_events", []):
        r = analyze_event(game, event, df, confound_info)
        results.append(r)

    out_dir = data_dir("processed")
    os.makedirs(out_dir, exist_ok=True)

    json_path = os.path.join(out_dir, f"{args.game_id}_event_study.json")
    with open(json_path, "w") as fh:
        json.dump({"game_id": args.game_id, "events": results}, fh, indent=2, default=str)
    log.info("Results saved -> %s", json_path)

    txt_path = os.path.join(out_dir, f"{args.game_id}_event_study_report.txt")
    _write_text_report(game, results, txt_path)


if __name__ == "__main__":
    main()
