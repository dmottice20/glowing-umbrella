"""
Fetch ESPN play-by-play for a game (used for confound checking only).

ESPN's endpoints are unofficial/undocumented. Responses are cached locally;
do not rely on these for anything latency-sensitive.

Usage:
    python src/fetch_espn_playbyplay.py --game_id fsu_stanford_2025_10_18

If espn_event_id is null in games.yaml, this script first tries to discover
it via the ESPN scoreboard API filtered by date and teams.
"""
import argparse
import json
import logging
import os
import sys
import time

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from config_loader import get_game, data_dir

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger(__name__)

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_GAMES_YAML = os.path.join(_REPO_ROOT, "config", "games.yaml")

ESPN_SCOREBOARD_URL = "https://site.api.espn.com/apis/site/v2/sports/football/college-football/scoreboard"
ESPN_SUMMARY_URL = "https://site.api.espn.com/apis/site/v2/sports/football/college-football/summary"

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "Mozilla/5.0 (research/offline-study)"})


def _get(url: str, params: dict = None) -> dict:
    resp = _SESSION.get(url, params=params, timeout=20)
    resp.raise_for_status()
    time.sleep(0.5)  # polite throttle — ESPN is not a paid API
    return resp.json()


def _save_raw(filename: str, data: object) -> str:
    out_dir = data_dir("raw", "espn")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, filename)
    if os.path.exists(path):
        log.warning("Raw ESPN file already exists (not overwriting): %s", path)
        return path
    with open(path, "w") as fh:
        json.dump(data, fh, indent=2)
    log.info("Saved -> %s", path)
    return path


def discover_espn_event_id(game: dict) -> str | None:
    """
    Try to find the ESPN event id from the scoreboard API.
    Returns the event id string, or None if not found.
    """
    date_str = game["date"].replace("-", "")  # "20251018"
    log.info("Searching ESPN scoreboard for %s on %s ...", game["away_team"], date_str)

    try:
        data = _get(ESPN_SCOREBOARD_URL, params={"dates": date_str, "limit": 100})
    except Exception as exc:
        log.error("ESPN scoreboard request failed: %s", exc)
        return None

    away_lower = game["away_team"].lower()
    home_lower = game["home_team"].lower()

    for event in data.get("events", []):
        name = (event.get("name") or event.get("shortName") or "").lower()
        if (away_lower in name or "florida state" in name or "fsu" in name) and (
            home_lower in name or "stanford" in name
        ):
            event_id = event["id"]
            log.info("Found ESPN event id: %s  (%s)", event_id, event.get("name"))
            return event_id

    log.warning(
        "ESPN event not found for %s vs %s on %s. "
        "Try browsing espn.com/college-football and extracting the gameId from the URL.",
        game["away_team"], game["home_team"], game["date"],
    )
    return None


def _update_espn_event_id(game_id: str, event_id: str):
    import yaml
    with open(_GAMES_YAML) as fh:
        cfg = yaml.safe_load(fh)
    for g in cfg["games"]:
        if g["id"] == game_id:
            g["espn_event_id"] = event_id
            break
    with open(_GAMES_YAML, "w") as fh:
        yaml.dump(cfg, fh, default_flow_style=False, sort_keys=False)
    log.info("games.yaml updated: espn_event_id -> %s", event_id)


def pull_play_by_play(game: dict) -> str | None:
    """Fetch full play-by-play JSON. Returns saved file path or None on failure."""
    event_id = game.get("espn_event_id")
    if not event_id:
        event_id = discover_espn_event_id(game)
        if event_id:
            _update_espn_event_id(game["id"], event_id)
    if not event_id:
        log.error(
            "Cannot pull play-by-play: espn_event_id is unknown for %s. "
            "Manual lookup required.",
            game["id"],
        )
        return None

    log.info("Fetching ESPN play-by-play for event %s ...", event_id)
    try:
        data = _get(ESPN_SUMMARY_URL, params={"event": event_id})
    except Exception as exc:
        log.error("ESPN summary request failed: %s", exc)
        return None

    return _save_raw(f"{game['id']}_espn_playbyplay.json", data)


def main():
    parser = argparse.ArgumentParser(description="Fetch ESPN play-by-play for a game.")
    parser.add_argument("--game_id", required=True, help="Game id from config/games.yaml")
    args = parser.parse_args()

    game = get_game(args.game_id)
    log.info("Game: %s vs %s on %s", game["away_team"], game["home_team"], game["date"])
    pull_play_by_play(game)


if __name__ == "__main__":
    main()
