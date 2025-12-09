#!/usr/bin/env python3
import sys, pandas as pd, numpy as np

src = sys.argv[1] if len(sys.argv)>1 else "arena_participants_named.csv"
out = sys.argv[2] if len(sys.argv)>2 else "all_champions_augment_ranks.csv"

df = pd.read_csv(src)

# Normalize key columns
champ_col = "championName" if "championName" in df.columns else ("champion" if "champion" in df.columns else None)
place_col = "placement" if "placement" in df.columns else None
aug_ids_col = "augmentIds" if "augmentIds" in df.columns else None
aug_names_col = "augmentNames" if "augmentNames" in df.columns else None

missing = [c for c in [champ_col, place_col] if c is None]
if missing:
    raise SystemExit(f"Missing required columns (need championName/champion and placement). Found: {df.columns.tolist()}")

def split_augs(row):
    # Prefer names if non-empty; else IDs
    names = []
    if aug_names_col and pd.notna(row.get(aug_names_col)):
        names = [x.strip() for x in str(row[aug_names_col]).split("|") if x.strip()]
    ids = []
    if not names and aug_ids_col and pd.notna(row.get(aug_ids_col)):
        ids = [x.strip() for x in str(row[aug_ids_col]).split("|") if x.strip()]
    return names if names else ids

rows = []
for _, r in df.iterrows():
    champ = r[champ_col]
    placement = r[place_col]
    augs = split_augs(r)[:3]  # first three per player
    for a in augs:
        if a != "" and pd.notna(a):
            rows.append({"champion": champ, "augment": a, "placement": placement})

long = pd.DataFrame(rows)
if long.empty:
    raise SystemExit("No augment rows found (augmentIds/augmentNames empty?).")

agg = (long.groupby(["champion","augment"], as_index=False)
            .agg(games=("placement","count"),
                 avg_placement=("placement","mean"))
      )

agg.to_csv(out, index=False)
print(f"wrote {out} rows={len(agg)} from {len(long)} placements")
