#!/usr/bin/env python3
"""
Precompute aggregates so the UI doesn't have to parse the full CSV.
Reads:
  - data/arena_participants_all_with_names.csv
  - arena_items.csv (optional; we also read itemIds from participants)
Writes:
  - data/precomputed_stats.json
"""
import csv
import json
from collections import defaultdict
from pathlib import Path

PARTICIPANTS = Path("data/arena_participants_all_with_names.csv")
ITEMS_CSV = Path("arena_items.csv")
AUGMENTS = Path("augments.json")
OUTPUT = Path("data/precomputed_stats.json")


def load_aug_meta():
    meta = {}
    if not AUGMENTS.exists():
        return meta
    with AUGMENTS.open(encoding="utf-8") as f:
        arr = json.load(f)
    for a in arr:
        aid = str(a.get("id"))
        nm = a.get("name") or aid
        rar = (a.get("rarity") or "").lower()
        if "silver" in rar:
            rar = "silver"
        elif "gold" in rar:
            rar = "gold"
        elif "pris" in rar:
            rar = "prismatic"
        else:
            rar = "unknown"
        meta[aid] = {"id": aid, "name": nm, "rarity": rar}
    return meta


def main():
    if not PARTICIPANTS.exists():
        raise SystemExit(f"Missing participants CSV: {PARTICIPANTS}")

    aug_meta = load_aug_meta()

    # itemsByKey from arena_items.csv (matchId|puuid -> [itemIds...])
    items_by_key = {}
    if ITEMS_CSV.exists():
        with ITEMS_CSV.open(encoding="utf-8", newline="") as f:
            r = csv.DictReader(f)
            for row in r:
                mid = (row.get("matchId") or "").strip()
                p = (row.get("puuid") or "").strip()
                item_ids = (row.get("itemIds") or "").strip()
                if not mid or not p or not item_ids:
                    continue
                items = [s for s in item_ids.split("|") if s and s != "0"]
                items_by_key[f"{mid}|{p}"] = items

    stats_by_champ = {}
    overall = {"totalGames": 0, "sumPlacements": 0, "wins": 0, "aug": {}}
    games_by_champ = defaultdict(list)
    item_stats = {}
    duo_partners = defaultdict(lambda: defaultdict(lambda: {"games": 0, "sumPlacements": 0, "wins": 0}))
    counters = defaultdict(lambda: defaultdict(lambda: {"games": 0, "sumPlacements": 0, "wins": 0}))

    matches_by_id = defaultdict(list)  # matchId -> list of {championName, placement}

    def ensure_champ(ch):
        if ch not in stats_by_champ:
            stats_by_champ[ch] = {"totalGames": 0, "sumPlacements": 0, "wins": 0, "aug": {}}
        return stats_by_champ[ch]

    with PARTICIPANTS.open(encoding="utf-8", newline="") as f:
        r = csv.DictReader(f)
        for row in r:
            if "matchId" not in row and "\ufeffmatchId" in row:
                row["matchId"] = row.pop("\ufeffmatchId")
            champ = (row.get("championName") or "").strip()
            match_id = (row.get("matchId") or "").strip()
            puuid = (row.get("puuid") or "").strip()
            place_s = (row.get("placement") or "").strip()
            ids_s = (row.get("augmentIds") or "").strip()
            names_s = (row.get("augmentNames") or "").strip()
            items_s = (row.get("itemIds") or "").strip()
            # only require core fields; if aug/item fields are missing, still count the game
            if not champ or not match_id or not puuid or not place_s:
                continue
            try:
                placement = int(place_s)
            except ValueError:
                continue

            aug_ids = [s for s in ids_s.split("|") if s]
            aug_names = [s for s in names_s.split("|")] if names_s else ["" for _ in aug_ids]

            key = f"{match_id}|{puuid}"
            items = items_by_key.get(key)
            if items is None:
                items = [s for s in items_s.split("|") if s and s != "0"]
                if items:
                    items_by_key[key] = items

            C = ensure_champ(champ)
            C["totalGames"] += 1
            C["sumPlacements"] += placement
            if placement == 1:
                C["wins"] += 1

            overall["totalGames"] += 1
            overall["sumPlacements"] += placement
            if placement == 1:
                overall["wins"] += 1

            games_by_champ[champ].append({
                "matchId": match_id,
                "puuid": puuid,
                "placement": placement,
                "augIds": aug_ids,
                "augNames": aug_names,
                "items": items,
                "championName": champ,
            })

            matches_by_id[match_id].append({"championName": champ, "placement": placement})

            # aug stats
            for j, aid in enumerate(aug_ids):
                meta = aug_meta.get(aid)
                nm = aug_names[j] if j < len(aug_names) and aug_names[j] else (meta["name"] if meta else aid)
                rar = meta["rarity"] if meta else "unknown"
                if aid not in C["aug"]:
                    C["aug"][aid] = {"id": aid, "name": nm, "rarity": rar, "games": 0, "wins": 0, "sumPlacements": 0}
                A = C["aug"][aid]
                A["games"] += 1
                A["sumPlacements"] += placement
                if placement == 1:
                    A["wins"] += 1

                if aid not in overall["aug"]:
                    overall["aug"][aid] = {"id": aid, "name": nm, "rarity": rar, "games": 0, "wins": 0, "sumPlacements": 0}
                OA = overall["aug"][aid]
                OA["games"] += 1
                OA["sumPlacements"] += placement
                if placement == 1:
                    OA["wins"] += 1

            # item stats
            if items:
                seen_items = set()
                for iid in items:
                    if not iid or iid == "0" or iid in seen_items:
                        continue
                    seen_items.add(iid)
                    entry = item_stats.setdefault(iid, {"id": iid, "games": 0, "wins": 0, "sumPlacements": 0})
                    entry["games"] += 1
                    entry["sumPlacements"] += placement
                    if placement == 1:
                        entry["wins"] += 1

    # Duo partners and counters
    for plist in matches_by_id.values():
        if len(plist) < 2:
            continue
        by_place = defaultdict(list)
        for r in plist:
            by_place[r["placement"]].append(r)
        for team in by_place.values():
            if len(team) < 2:
                continue
            for i in range(len(team)):
                for j in range(len(team)):
                    if i == j:
                        continue
                    ci = team[i]["championName"]
                    cj = team[j]["championName"]
                    p = team[i]["placement"]
                    dp = duo_partners[ci][cj]
                    dp["games"] += 1
                    dp["sumPlacements"] += p
                    if p == 1:
                        dp["wins"] += 1

                    opp = counters[ci][cj]
                    opp["games"] += 1
                    opp["sumPlacements"] += team[j]["placement"]
                    if team[j]["placement"] == 1:
                        opp["wins"] += 1

    output = {
        "statsByChamp": stats_by_champ,
        "overallStats": overall,
        "gamesByChamp": games_by_champ,
        "itemStatsGlobal": item_stats,
        "itemsByKey": items_by_key,
        "duoPartners": duo_partners,
        "counters": counters,
        "allChamps": sorted(stats_by_champ.keys()),
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with OUTPUT.open("w", encoding="utf-8") as f:
        json.dump(output, f)
    print(f"Wrote {OUTPUT} (champs: {len(stats_by_champ):,})")


if __name__ == "__main__":
    main()
