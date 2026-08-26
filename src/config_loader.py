"""Loads games.yaml and reporters.yaml; resolves a game by id."""
import os
import yaml


_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_yaml(rel_path: str) -> dict:
    path = os.path.join(_REPO_ROOT, rel_path)
    with open(path) as fh:
        return yaml.safe_load(fh)


def get_game(game_id: str) -> dict:
    games_cfg = _load_yaml("config/games.yaml")
    for game in games_cfg["games"]:
        if game["id"] == game_id:
            return game
    raise ValueError(f"Game id '{game_id}' not found in config/games.yaml")


def get_reporters() -> dict:
    return _load_yaml("config/reporters.yaml").get("reporters", {})


def data_dir(*parts: str) -> str:
    return os.path.join(_REPO_ROOT, "data", *parts)
