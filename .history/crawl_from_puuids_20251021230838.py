#!/usr/bin/env python3
"""
crawl_from_puuids.py
Seed the Arena crawler directly with a CSV of PUUIDs.

Expected input CSV (default: /mnt/data/seed_puuids.csv):
- Columns: riot_id (optional), puuid (required)

Usage example:
  python /mnt/data/crawl_from_puuids.py     --seeds-csv /mnt/data/seed_puuids.csv     --region americas     --target-matches 40000     --out-csv /mnt/data/arena_participants.csv     --augment-json /mnt/data/augments.json
"""
import csv
import logging
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Set
from typing import List, Dict


from riot_toolkit import (
    fetch_match,
    puuid_to_recent_match_ids,
    load_augment_map,
    write_participants_csv,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

VALID_REGIONS = {"americas", "europe", "asia"}

@dataclass
class State:
    region: str
    out_csv: Path
    augment_map_path: Path
    seen_matches: Set[str] = field(default_factory=set)
    seen_puuids: Set[str] = field(default_factory=set)

def read_seed_puuids(csv_path: Path) -> List[str]:
    puuids = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            p = (row.get("puuid") or "").strip()
            if p:
                puuids.append(p)
    return puuids

def is_arena_match(payload: dict) -> bool:
    try:
        info = payload["info"]
        return info.get("queueId") == 1700 or info.get("gameMode") == "CHERRY"
    except Exception:
        return False

def _extract_aug_ids(p: dict) -> List[int]:
    arr = p.get("playerAugmentIds")
    if isinstance(arr, list) and any(arr):
        return [int(x) for x in arr if isinstance(x, (int, float)) and int(x)>0]
    ids = []
    for i in range(1, 7):
        v = p.get(f"playerAugment{i}")
        if isinstance(v, (int, float)) and int(v) > 0:
            ids.append(int(v))
    return ids

def extract_participant_rows(payload: dict, augment_map: Dict[int, str]) -> List[dict]:
    info = payload["info"]
    match_id = payload.get("metadata", {}).get("matchId")
    rows = []
    for p in info.get("participants", []):
        aug_ids = _extract_aug_ids(p)
        aug_names = [augment_map.get(int(a), str(a)) for a in aug_ids]
        rows.append({
            "matchId": match_id,
            "gameCreation": info.get("gameCreation"),
            "gameVersion": info.get("gameVersion"),
            "gameDuration": info.get("gameDuration"),
            "queueId": info.get("queueId"),
            "gameMode": info.get("gameMode"),
            "puuid": p.get("puuid"),
            "summonerName": p.get("summonerName"),
            "platformId": p.get("platformId"),
            "championName": p.get("championName"),
            "placement": p.get("placement"),
            "augmentIds": "|".join(map(str, aug_ids)),
            "augmentNames": "|".join(aug_names),
        })
    return rows


def crawl_from_puuids(seeds_csv: Path, region: str, target_matches: int, *, out_csv: Path, augment_json: Path):
    region = region.lower()
    if region not in VALID_REGIONS:
        raise SystemExit(f"--region must be one of {sorted(VALID_REGIONS)}")

    seed_puuids = read_seed_puuids(seeds_csv)
    if not seed_puuids:
        raise SystemExit("No PUUIDs found in seeds CSV (expected a 'puuid' column).")

    st = State(region=region, out_csv=out_csv, augment_map_path=augment_json)
    augment_map = load_augment_map(augment_json)

    q = deque(seed_puuids)

    while len(st.seen_matches) < target_matches and q:
        puuid = q.popleft()
        if puuid in st.seen_puuids:
            continue
        st.seen_puuids.add(puuid)

        match_ids = puuid_to_recent_match_ids(st.region, puuid, count=50)
        if not match_ids:
            continue

        for mid in match_ids:
            if mid in st.seen_matches:
                continue
            payload = fetch_match(st.region, mid)
            if not payload or not is_arena_match(payload):
                continue

            st.seen_matches.add(mid)
            rows = extract_participant_rows(payload, augment_map)
            write_participants_csv(st.out_csv, rows)

            for ppu in payload.get("metadata", {}).get("participants", []):
                if ppu not in st.seen_puuids:
                    q.append(ppu)

        logging.info("Progress: %d matches, %d puuids queued", len(st.seen_matches), len(q))

    logging.info("Finished: wrote %d unique Arena matches to %s", len(st.seen_matches), out_csv)

if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds-csv", default="seed_puuids.csv", help="CSV with column 'puuid' (riot_id optional)")
    ap.add_argument("--region", default="americas", help="Routing region for MatchV5: americas|europe|asia")
    ap.add_argument("--target-matches", type=int, default=40000)
    ap.add_argument("--out-csv", default="/mnt/data/arena_participants.csv")
    ap.add_argument("--augment-json", default="/mnt/data/augments.json")
    args = ap.parse_args()

    crawl_from_puuids(Path(args.seeds_csv), args.region, args.target_matches, out_csv=Path(args.out_csv), augment_json=Path(args.augment_json))
