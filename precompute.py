#!/usr/bin/env python3
"""
Precompute all stats from arena_participants_merged.csv into a single JSON.
Output: data/precomputed.json
"""
import csv, json, os
from collections import defaultdict

DATA_PATH    = 'data/arena_participants_merged.csv'
AUGMENTS_JSON = 'augments.json'
OUT_PATH     = 'data/precomputed.json'
TARGET_PATCHES   = {'16.9', '16.10'}
EXCLUDED_ITEMS   = {'3348', '0', '', '3112', '3177', '3184', '223112', '223177', '223184'}

with open(AUGMENTS_JSON) as f:
    aug_list = json.load(f)

RARITY = {0: 'silver', 1: 'gold', 2: 'prismatic'}
aug_meta = {}
for a in aug_list:
    aug_meta[str(a['id'])] = {'name': a.get('name', str(a['id'])), 'rarity': RARITY.get(a.get('rarity', 0), 'silver')}

champ_stats   = {}  # champ -> {g, w, sp}
champ_augs    = {}  # champ -> {augId -> {g, w, sp, n, r}}
champ_records = {}  # champ -> [[placement, [augIds], [itemIds]], ...]
match_parts   = {}  # matchId -> [{c, p}]
item_stats    = {}  # itemId -> {g, w, sp}

print("Reading CSV...", flush=True)
seen = set()

with open(DATA_PATH, encoding='utf-8') as f:
    reader = csv.DictReader(f)
    for i, row in enumerate(reader):
        if i % 100000 == 0:
            print(f"  {i} rows...", flush=True)

        patch = row.get('patch', '')
        if not any(patch.startswith(p) for p in TARGET_PATCHES):
            continue

        matchId = row.get('matchId', '').strip()
        puuid   = row.get('puuid', '').strip()
        key = f"{matchId}|{puuid}"
        if key in seen:
            continue
        seen.add(key)

        champ   = row.get('championName', '').strip()
        place_s = row.get('placement', '').strip()
        if not champ or not place_s.isdigit():
            continue
        placement = int(place_s)

        aug_ids_raw   = [x.strip() for x in row.get('augmentIds', '').split('|')   if x.strip()]
        aug_names_raw = [x.strip() for x in row.get('augmentNames', '').split('|')]
        item_ids_raw  = [x.strip() for x in row.get('itemIds', '').split('|')
                         if x.strip() and x.strip() not in EXCLUDED_ITEMS]

        # Champion stats
        if champ not in champ_stats:
            champ_stats[champ] = {'g': 0, 'w': 0, 'sp': 0}
        cs = champ_stats[champ]
        cs['g']  += 1
        cs['sp'] += placement
        if placement == 1:
            cs['w'] += 1

        # Augment stats per champ
        if champ not in champ_augs:
            champ_augs[champ] = {}
        ca = champ_augs[champ]
        for j, aug_id in enumerate(aug_ids_raw):
            if aug_id not in ca:
                name   = aug_names_raw[j] if j < len(aug_names_raw) else aug_meta.get(aug_id, {}).get('name', aug_id)
                rarity = aug_meta.get(aug_id, {}).get('rarity', 'unknown')
                ca[aug_id] = {'g': 0, 'w': 0, 'sp': 0, 'n': name, 'r': rarity}
            ca[aug_id]['g']  += 1
            ca[aug_id]['sp'] += placement
            if placement == 1:
                ca[aug_id]['w'] += 1

        # Item stats
        for item_id in item_ids_raw:
            if item_id not in item_stats:
                item_stats[item_id] = {'g': 0, 'w': 0, 'sp': 0}
            s = item_stats[item_id]
            s['g']  += 1
            s['sp'] += placement
            if placement == 1:
                s['w'] += 1

        # Compact records for dynamic filtering
        if champ not in champ_records:
            champ_records[champ] = []
        aug_ids_int  = [int(x) for x in aug_ids_raw  if x.isdigit()]
        item_ids_int = [int(x) for x in item_ids_raw if x.isdigit()]
        champ_records[champ].append([placement, aug_ids_int, item_ids_int])

        # Match participants for duo/counter computation
        if matchId:
            if matchId not in match_parts:
                match_parts[matchId] = []
            match_parts[matchId].append({'c': champ, 'p': placement})

print(f"Processed {len(seen)} rows across {len(match_parts)} matches", flush=True)
print("Computing duos and counters...", flush=True)

duos     = {}  # champ -> {partner -> {g, w, sp}}
counters = {}  # champ -> {partner -> {g, w, sp}}  (partner's placement)

for matchId, plist in match_parts.items():
    if len(plist) < 2:
        continue
    by_place = defaultdict(list)
    for p in plist:
        by_place[p['p']].append(p)

    for team in by_place.values():
        if len(team) < 2:
            continue
        for i in range(len(team)):
            for j in range(len(team)):
                if i == j:
                    continue
                ci = team[i]['c']
                cj = team[j]['c']
                pi = team[i]['p']
                pj = team[j]['p']  # == pi (same team)

                if ci not in duos:
                    duos[ci] = {}
                if cj not in duos[ci]:
                    duos[ci][cj] = {'g': 0, 'w': 0, 'sp': 0}
                d = duos[ci][cj]
                d['g']  += 1
                d['sp'] += pi
                if pi == 1:
                    d['w'] += 1

                if ci not in counters:
                    counters[ci] = {}
                if cj not in counters[ci]:
                    counters[ci][cj] = {'g': 0, 'w': 0, 'sp': 0}
                c = counters[ci][cj]
                c['g']  += 1
                c['sp'] += pj
                if pj == 1:
                    c['w'] += 1

print("Writing JSON...", flush=True)
out = {
    'meta':         {'matches': len(match_parts)},
    'champStats':   champ_stats,
    'champAugs':    champ_augs,
    'champRecords': champ_records,
    'augMeta':      aug_meta,
    'duos':         duos,
    'counters':     counters,
    'itemStats':    item_stats,
}

with open(OUT_PATH, 'w') as f:
    json.dump(out, f)

size_mb = os.path.getsize(OUT_PATH) / (1024 * 1024)
print(f"Done! {OUT_PATH} — {size_mb:.1f} MB", flush=True)
