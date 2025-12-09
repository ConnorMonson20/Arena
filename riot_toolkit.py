#!/usr/bin/env python3
"""
riot_toolkit.py
Utilities for Riot MatchV5 crawling + CSV writing.

Env:
  # Single key (existing behavior):
  #   export RIOT_API_KEY="RGAPI-XXXX"
  #
  # Multiple keys (round-robin):
  #   export RIOT_API_KEYS="RGAPI-AAA,RGAPI-BBB,RGAPI-CCC"

Exposed helpers:
  - fetch_match(region, match_id, session=None, max_retries=5) -> dict|None
  - puuid_to_recent_match_ids(region, puuid, start=0, count=50, session=None, max_retries=5) -> list[str]
  - load_augment_map(path) -> dict[int, str]
  - write_participants_csv(out_csv_path, rows)  # fixed schema with augment columns
"""

from __future__ import annotations

import os
import time
import json
import csv
from pathlib import Path
from typing import Dict, List, Optional

import requests

# ---------------------------
# Config / Constants
# ---------------------------

VALID_REGIONS = {"americas", "europe", "asia"}

# Fixed schema so augment columns are ALWAYS present in the header
ARENA_FIELDS = [
    "matchId",
    "gameCreation",
    "gameVersion",
    "patch",  # derived from gameVersion (e.g., "14.5")
    "gameDuration",
    "queueId",
    "gameMode",
    "puuid",
    "summonerName",
    "platformId",
    "championName",
    "placement",
    "augmentIds",
    "augmentNames",
    "itemIds",
]
# Lightweight schema for per-participant item rows (used by UI)
ITEM_FIELDS = ["matchId", "puuid", "championName", "placement", "itemIds"]

DEFAULT_TIMEOUT = 15  # seconds


# ---------------------------
# Internal helpers
# ---------------------------

_API_KEYS: Optional[list[str]] = None
_API_KEY_INDEX: int = 0


def _load_api_keys() -> list[str]:
    """
    Load one or more API keys from the environment.
    Prefer RIOT_API_KEYS (comma-separated) if set; otherwise fall back to RIOT_API_KEY.
    """
    global _API_KEYS
    if _API_KEYS is not None:
        return _API_KEYS

    keys: list[str] = []

    multi = os.getenv("RIOT_API_KEYS", "").strip()
    if multi:
        for part in multi.split(","):
            k = part.strip()
            if k:
                keys.append(k)
    else:
        single = os.getenv("RIOT_API_KEY") or ""
        if single:
            keys.append(single.strip())

    if not keys:
        raise RuntimeError("RIOT_API_KEY or RIOT_API_KEYS not set in environment.")

    _API_KEYS = keys
    return keys


def _get_api_key() -> str:
    """
    Return an API key. If multiple keys are configured via RIOT_API_KEYS,
    rotate through them in a simple round-robin fashion.
    """
    global _API_KEY_INDEX
    keys = _load_api_keys()
    if len(keys) == 1:
        return keys[0]
    key = keys[_API_KEY_INDEX % len(keys)]
    _API_KEY_INDEX += 1
    return key


def _normalize_region(region: str) -> str:
    r = (region or "").strip().lower()
    if r not in VALID_REGIONS:
        raise ValueError(f"region must be one of {sorted(VALID_REGIONS)}; got '{region}'")
    return r


def _get_session(session: Optional[requests.Session] = None) -> requests.Session:
    if session is not None:
        return session
    s = requests.Session()
    # Keep-alive by default; you can tweak adapters if needed
    return s


def _backoff_sleep(resp: Optional[requests.Response], attempt: int, base: float = 1.0, cap: float = 10.0):
    """Sleep using Retry-After if present; otherwise exponential backoff."""
    if resp is not None:
        ra = resp.headers.get("Retry-After")
        if ra:
            try:
                wait = float(ra)
                time.sleep(max(0.0, wait))
                return
            except Exception:
                pass
    # Exponential backoff: 1, 2, 4, 8, 10...
    sleep_for = min(base * (2 ** max(0, attempt - 1)), cap)
    time.sleep(sleep_for)


# ---------------------------
# Public: Riot API calls
# ---------------------------

def puuid_to_recent_match_ids(
    region: str,
    puuid: str,
    start: int = 0,
    count: int = 60,
    session: Optional[requests.Session] = None,
    max_retries: int = 5,
    queue: Optional[int] = 1700,
) -> List[str]:
    """
    GET /lol/match/v5/matches/by-puuid/{puuid}/ids
    https://{router}.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids?start=0&count=50
    Router is one of: americas|europe|asia
    """
    router = _normalize_region(region)
    key = _get_api_key()
    s = _get_session(session)

    url = f"https://{router}.api.riotgames.com/lol/match/v5/matches/by-puuid/{puuid}/ids"
    params = {"start": int(start), "count": int(count)}
    if queue is not None:
        params["queue"] = int(queue)

    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = s.get(url, headers={"X-Riot-Token": key}, params=params, timeout=DEFAULT_TIMEOUT)
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, list):
                    return [str(x) for x in data]
                return []
            if resp.status_code in (429, 500, 503):
                _backoff_sleep(resp, attempt)
                continue
            if resp.status_code == 404:
                return []
            # Other statuses — small backoff then retry
            _backoff_sleep(resp, attempt)
        except requests.RequestException as e:
            last_err = e
            _backoff_sleep(None, attempt)

    # If we get here, failed
    return []


def fetch_match(
    region: str,
    match_id: str,
    session: Optional[requests.Session] = None,
    max_retries: int = 5,
) -> Optional[dict]:
    """
    GET /lol/match/v5/matches/{matchId}
    https://{router}.api.riotgames.com/lol/match/v5/matches/{matchId}
    """
    router = _normalize_region(region)
    key = _get_api_key()
    s = _get_session(session)

    url = f"https://{router}.api.riotgames.com/lol/match/v5/matches/{match_id}"

    last_err = None
    for attempt in range(1, max_retries + 1):
        try:
            resp = s.get(url, headers={"X-Riot-Token": key}, timeout=DEFAULT_TIMEOUT)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code in (429, 500, 503):
                _backoff_sleep(resp, attempt)
                continue
            if resp.status_code == 404:
                return None
            _backoff_sleep(resp, attempt)
        except requests.RequestException as e:
            last_err = e
            _backoff_sleep(None, attempt)

    return None


# ---------------------------
# Public: augments mapping
# ---------------------------

def load_augment_map(path: str | Path) -> Dict[int, str]:
    """
    Load an id -> name map from augments.json.
    Supports both:
      - dict form: { "71": "Scoped Weapons", ... }
      - list form: [ {"id":71, "nameTRA":"Scoped Weapons", "rarity":"kGold"}, ... ]
    """
    p = Path(path)
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)

    id_to_name: Dict[int, str] = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if str(k).isdigit():
                id_to_name[int(k)] = str(v)
    elif isinstance(data, list):
        for obj in data:
            try:
                aid = int(obj.get("id"))
            except Exception:
                continue
            # prefer nameTRA, then name/augmentName/title
            nm = obj.get("nameTRA") or obj.get("name") or obj.get("augmentName") or obj.get("title") or str(aid)
            id_to_name[aid] = str(nm)
    else:
        raise ValueError("Unsupported augments.json format")

    return id_to_name


# ---------------------------
# Public: CSV writer (fixed schema)
# ---------------------------

def write_participants_csv(out_csv_path: str | Path, rows: List[Dict]):
    """
    Append participant rows to CSV using a FIXED schema (ARENA_FIELDS).
    Ensures header contains augmentIds/augmentNames from the first write,
    and guarantees those keys exist on every row (default empty string).
    """
    out_path = Path(out_csv_path)
    existed = out_path.exists()

    with out_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=ARENA_FIELDS, extrasaction="ignore")
        if not existed:
            writer.writeheader()

        for r in rows:
            # Guarantee augment keys exist so they never get dropped
            r.setdefault("augmentIds", "")
            r.setdefault("augmentNames", "")
            # Coerce all keys in schema to strings (some sources may pass None)
            safe_row = {k: ("" if r.get(k) is None else r.get(k)) for k in ARENA_FIELDS}
            writer.writerow(safe_row)


def write_items_csv(out_csv_path: str | Path, rows: List[Dict]):
    """
    Append per-participant item rows to CSV using ITEM_FIELDS.
    Expects rows to already contain itemIds joined by '|'.
    """
    out_path = Path(out_csv_path)
    existed = out_path.exists()
    with out_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=ITEM_FIELDS, extrasaction="ignore")
        if not existed:
            writer.writeheader()
        for r in rows:
            writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in ITEM_FIELDS})
