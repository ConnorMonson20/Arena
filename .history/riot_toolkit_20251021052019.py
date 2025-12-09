#!/usr/bin/env python3
from typing import List, Dict
import os, time, json, csv, pathlib, requests

BASE = "https://americas.api.riotgames.com"

def _key() -> str:
    k = os.getenv("RIOT_API_KEY")
    if not k:
        p = pathlib.Path("riot.key")
        if p.exists():
            k = p.read_text(encoding="utf-8").strip()
    if not k:
        raise SystemExit("Missing RIOT_API_KEY (or riot.key).")
    return k

def _hdr() -> Dict[str, str]:
    return {"X-Riot-Token": _key()}

def riot_get(url: str, tries: int = 6, base_sleep: float = 1.25):
    for i in range(tries):
        r = requests.get(url, headers=_hdr(), timeout=20)
        if r.status_code == 200:
            try:
                return r.json()
            except Exception:
                return None
        if r.status_code in (429, 500, 503):
            time.sleep(base_sleep * (2 ** i))
            continue
        return None
    return None

def load_augment_map(path: str) -> Dict[int, str]:
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    out: Dict[int, str] = {}
    if isinstance(data, list):
        for it in data:
            try:
                _id = int(it["id"])
                out[_id] = it.get("nameTRA") or it.get("name") or str(_id)
            except Exception:
                pass
    elif isinstance(data, dict):
        for k, v in data.items():
            try:
                out[int(k)] = str(v)
            except Exception:
                pass
    return out

CSV_FIELDS = [
    "matchId","gameCreation","gameDuration","queueId","gameMode",
    "puuid","summonerName","platformId","championName","placement",
    "augmentIds","augmentNames"
]

def write_participants_csv(path: str, rows: List[dict]) -> None:
    if not rows:
        return
    new = not pathlib.Path(path).exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if new:
            w.writeheader()
        for r in rows:
            w.writerow(r)

from typing import Optional

def puuid_to_match_ids_paginated(
    region: str,
    puuid: str,
    *,
    per_page: int = 100,
    max_per_puuid: int = 500,
    days: Optional[int] = 14
) -> List[str]:

    per_page = max(1, min(100, int(per_page)))
    params = f"queue=1700"
    if days and days > 0:
        start_time = int(time.time()) - days * 24 * 3600
        params += f"&startTime={start_time}"
    out: List[str] = []
    start = 0
    while len(out) < max_per_puuid:
        remaining = max_per_puuid - len(out)
        count = per_page if remaining >= per_page else remaining
        url = (f"{BASE}/lol/match/v5/matches/by-puuid/{puuid}/ids?"
               f"{params}&start={start}&count={count}")
        batch = riot_get(url)
        if not batch or not isinstance(batch, list):
            break
        out.extend(batch)
        if len(batch) < count:
            break
        start += count
    seen = set()
    uniq: List[str] = []
    for mid in out:
        if mid not in seen:
            seen.add(mid)
            uniq.append(mid)
    return uniq

def fetch_match(match_id: str):
    return riot_get(f"{BASE}/lol/match/v5/matches/{match_id}")
