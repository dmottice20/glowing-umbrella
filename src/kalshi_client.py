"""
Kalshi API client with RSA-signed authentication.

Kalshi's REST API requires HMAC-signed (or RSA-signed) requests for most endpoints.
Historical candlestick data is available on authenticated endpoints only — public
access is not documented. Credentials are loaded from .env.

Docs: https://trading-api.readme.io/reference/overview
"""
import base64
import os
import time
import datetime as dt
from pathlib import Path

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from dotenv import load_dotenv

load_dotenv()

_API_BASE = os.getenv("KALSHI_API_BASE_URL", "https://trading-api.kalshi.com/trade-api/v2")
_KEY_ID = os.getenv("KALSHI_API_KEY_ID", "")
_KEY_PATH = os.getenv("KALSHI_PRIVATE_KEY_PATH", "")


def _load_private_key():
    if not _KEY_PATH:
        raise EnvironmentError(
            "KALSHI_PRIVATE_KEY_PATH not set in .env. "
            "See .env.example for setup instructions."
        )
    key_bytes = Path(_KEY_PATH).read_bytes()
    return serialization.load_pem_private_key(key_bytes, password=None)


def _sign_request(method: str, path: str, timestamp_ms: int) -> str:
    """Return base64-encoded RSA-SHA256 signature for the Kalshi auth header."""
    key = _load_private_key()
    msg = f"{timestamp_ms}{method.upper()}{path}".encode()
    sig = key.sign(msg, padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(sig).decode()


def _auth_headers(method: str, path: str) -> dict:
    if not _KEY_ID:
        raise EnvironmentError(
            "KALSHI_API_KEY_ID not set in .env. "
            "See .env.example for setup instructions."
        )
    ts = int(time.time() * 1000)
    sig = _sign_request(method, path, ts)
    return {
        "KALSHI-ACCESS-KEY": _KEY_ID,
        "KALSHI-ACCESS-TIMESTAMP": str(ts),
        "KALSHI-ACCESS-SIGNATURE": sig,
    }


def get_market(ticker: str) -> dict:
    """
    Fetch market metadata for a single ticker.
    Used to verify the ticker resolves to the expected game.
    """
    path = f"/markets/{ticker}"
    headers = _auth_headers("GET", path)
    resp = requests.get(_API_BASE + path, headers=headers, timeout=15)
    resp.raise_for_status()
    return resp.json()


def search_markets(series_ticker: str = None, status: str = None) -> list[dict]:
    """
    Search markets by series ticker (fallback when primary ticker is unconfirmed).
    Returns a list of market dicts.
    """
    path = "/markets"
    params = {}
    if series_ticker:
        params["series_ticker"] = series_ticker
    if status:
        params["status"] = status
    headers = _auth_headers("GET", path)
    resp = requests.get(_API_BASE + path, headers=headers, params=params, timeout=15)
    resp.raise_for_status()
    return resp.json().get("markets", [])


def get_candlesticks(
    series_ticker: str,
    market_ticker: str,
    start_ts: int,
    end_ts: int,
    period_interval: int = 1,
) -> list[dict]:
    """
    Fetch 1-minute OHLCV candlesticks.

    Args:
        series_ticker: e.g. "KXNCAAFGAME"
        market_ticker: e.g. "KXNCAAFGAME-25OCT18FSUSTAN"
        start_ts: Unix timestamp (seconds) for window start
        end_ts: Unix timestamp (seconds) for window end
        period_interval: candle size in minutes (1 = 1-minute candles)

    Returns:
        List of candle dicts. May be empty if Kalshi has no data for this date range —
        this is logged loudly by the caller; do not treat silence as success.

    NOTE: Kalshi does not publicly document retention depth for historical candlestick
    data. Missing data for Oct 2025 is an expected possible outcome.
    """
    path = f"/series/{series_ticker}/markets/{market_ticker}/candlesticks"
    params = {
        "start_ts": start_ts,
        "end_ts": end_ts,
        "period_interval": period_interval,
    }
    headers = _auth_headers("GET", path)
    resp = requests.get(_API_BASE + path, headers=headers, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json().get("candlesticks", [])


def get_trades(
    ticker: str,
    min_ts: int = None,
    max_ts: int = None,
    limit: int = 100,
) -> list[dict]:
    """
    Fetch trade history for a market ticker in a time window.
    Used to get tick-level data around specific injury events.
    """
    path = "/markets/trades"
    params = {"ticker": ticker, "limit": limit}
    if min_ts is not None:
        params["min_ts"] = min_ts
    if max_ts is not None:
        params["max_ts"] = max_ts
    headers = _auth_headers("GET", path)
    resp = requests.get(_API_BASE + path, headers=headers, params=params, timeout=30)
    resp.raise_for_status()
    return resp.json().get("trades", [])
