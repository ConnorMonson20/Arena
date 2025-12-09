#!/usr/bin/env python3
import csv, json, os, time, pathlib, typing as T
import requests

# Basic resilient session
_SES = requests.Session()
_RETRY = (2.0, 4.0, 8.0)

def _key() -> str:
    k = os.environ.get("RIOT_API_KEY")
    if not k:
        raise RuntimeError("Set RIOT_API_KEY")
    return k

def _headers() -> dict:
    return {"X-Riot-Token": _key()}

def _region_host(region: str) -> str:
    region = region.lower()
    if region not in {"americas","europe","asia"}:
        raise ValueError("region must be americas|europe|asia")
    return f"https://{region}.api.riotgames.com"

def puuid_to_recent_match_ids(region: str, puuid: str, count: int = 100, start: int = 0) -> T.List[str]:
    base = _region_host(region)
    url = f"{base}/lol/match/v5/matches/by-puuid/{puuid}/ids?start={start}&count={count}"
    for i, backoff in enumerate([0.0, *_RETRY]):
        if backoff: time.sleep(backoff)
        r = _SES.get(url, headers=_headers(), timeout=20)
        if r.status_code == 429:
            time.sleep(2.5); continue
        if r.status_code == 200:
            try:
                arr = r.json()
                return arr if isinstance(arr, list) else []
            except Exception:
                return []
        if r.status_code in (502,503,504): 
            continue
        return []
    return []

def fetch_match(region: str, match_id: str) -> dict:
    base = _region_host(region)
    url = f"{base}/lol/match/v5/matches/{match_id}"
    for i, backoff in enumerate([0.0, *_RETRY]):
        if backoff: time.sleep(backoff)
        r = _SES.get(url, headers=_headers(), timeout=25)
        if r.status_code == 429:
            time.sleep(2.5); continue
        if r.status_code == 200:
            return r.json()
        if r.status_code in (502,503,504):
            continue
        return {}
    return {}

def load_augment_map(path: T.Union[str, pathlib.Path]) -> T.Dict[int, str]:
    p = pathlib.Path(path)
    with p.open("r", encoding="utf-8") as f:
        data = json.load(f)
    # Accept either {id: name} or list of objects with 'id'/'name'
    if isinstance(data, dict):
        return {int(k): str(v) for k, v in data.items()}
    out = {}
    for obj in data:
        try:
            out[int(obj.get("id"))] = str(obj.get("name") or obj.get("title") or obj.get("augmentName") or obj.get("AugmentName"))
        except Exception:
            continue
    return out

def write_participants_csv(out_csv: T.Union[str, pathlib.Path], rows: T.List[dict]) -> None:
    if not rows:
        return
    p = pathlib.Path(out_csv)
    p.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(rows[0].keys())
    exists = p.exists()
    with p.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            w.writeheader()
        w.writerows(rows)
