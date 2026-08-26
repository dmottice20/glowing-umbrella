"""
Confound checker: flags scoring plays or major game events that fall inside
the ±N-minute injury event window.

Usage:
    python src/confound_check.py --game_id fsu_stanford_2025_10_18

Output:
    data/processed/{game_id}_confound_check.json
    — lists each injury event as CLEAN or CONFOUNDED, with any overlapping plays.

A CONFOUNDED result is flagged, not dropped. The event study must show
confounded vs. clean events separately.
"""
import argparse
import datetime as dt
import json
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import get_game, data_dir

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

CONFOUND_WINDOW_MINUTES = 10

# ESPN play types considered confounders
CONFOUND_PLAY_TYPES = {
    "touchdown", "field goal", "extra point", "two-point", "safety",
    "kickoff", "punt", "turnover", "interception", "fumble",
}


def _load_raw_espn(game_id: str) -> dict | None:
    path = os.path.join(data_dir("raw", "espn"), f"{game_id}_espn_playbyplay.json")
    if not os.path.exists(path):
        log.error(
            "ESPN play-by-play file not found: %s\n"
            "Run fetch_espn_playbyplay.py --game_id %s first.",
            path, game_id,
        )
        return None
    with open(path) as fh:
        return json.load(fh)


def _extract_plays(espn_data: dict) -> list[dict]:
    """
    Extract a flat list of plays from ESPN summary JSON.
    Each play dict has: {text, clock, period, scoring, play_type}.
    """
    plays = []
    for drive in espn_data.get("drives", {}).get("previous", []):
        for play in drive.get("plays", []):
            plays.append({
                "text": play.get("text", ""),
                "clock": play.get("clock", {}).get("displayValue", ""),
                "period": play.get("period", {}).get("number"),
                "scoring": play.get("scoringPlay", False),
                "play_type": (play.get("type", {}).get("text") or "").lower(),
                "wallclock_ts": play.get("wallclock"),
            })
    return plays


def _is_confound(play: dict) -> bool:
    if play.get("scoring"):
        return True
    pt = play.get("play_type", "")
    return any(keyword in pt for keyword in CONFOUND_PLAY_TYPES)


def _parse_wallclock(ts_str: str | None) -> dt.datetime | None:
    if not ts_str:
        return None
    try:
        return dt.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
    except Exception:
        return None


def check_confounds(game: dict, espn_data: dict) -> list[dict]:
    """
    For each injury event, check whether any confounding plays fall within
    CONFOUND_WINDOW_MINUTES minutes on either side.
    Returns a list of event result dicts.
    """
    plays = _extract_plays(espn_data)
    results = []

    for event in game.get("injury_events", []):
        event_id = event["id"]
        wallclock_ts = event.get("wallclock_ts")
        if not wallclock_ts:
            log.warning("Event %s has no wallclock_ts — cannot check confounds.", event_id)
            results.append({
                "event_id": event_id,
                "status": "UNKNOWN",
                "reason": "wallclock_ts not set; confound check skipped",
                "overlapping_plays": [],
            })
            continue

        event_dt = dt.datetime.fromisoformat(wallclock_ts.replace("Z", "+00:00"))
        window_start = event_dt - dt.timedelta(minutes=CONFOUND_WINDOW_MINUTES)
        window_end = event_dt + dt.timedelta(minutes=CONFOUND_WINDOW_MINUTES)

        overlapping = []
        for play in plays:
            play_dt = _parse_wallclock(play.get("wallclock_ts"))
            if play_dt and window_start <= play_dt <= window_end and _is_confound(play):
                overlapping.append(play)

        if overlapping:
            status = "CONFOUNDED"
            log.warning(
                "Event %s is CONFOUNDED: %d overlapping scoring/major plays in ±%dm window.",
                event_id, len(overlapping), CONFOUND_WINDOW_MINUTES,
            )
        else:
            status = "CLEAN"
            log.info("Event %s: CLEAN (no confounding plays in ±%dm window).", event_id, CONFOUND_WINDOW_MINUTES)

        results.append({
            "event_id": event_id,
            "wallclock_ts": wallclock_ts,
            "window_start": window_start.isoformat(),
            "window_end": window_end.isoformat(),
            "status": status,
            "overlapping_play_count": len(overlapping),
            "overlapping_plays": overlapping,
        })

    return results


def main():
    parser = argparse.ArgumentParser(description="Check for confounding events around injuries.")
    parser.add_argument("--game_id", required=True)
    args = parser.parse_args()

    game = get_game(args.game_id)
    espn_data = _load_raw_espn(args.game_id)
    if espn_data is None:
        sys.exit(1)

    results = check_confounds(game, espn_data)

    out_dir = data_dir("processed")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{args.game_id}_confound_check.json")
    with open(out_path, "w") as fh:
        json.dump({"game_id": args.game_id, "events": results}, fh, indent=2)
    log.info("Confound check saved -> %s", out_path)


if __name__ == "__main__":
    main()
