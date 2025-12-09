#!/usr/bin/env python3
import sys, pandas as pd

src = sys.argv[1] if len(sys.argv)>1 else "arena_participants_named.csv"
df = pd.read_csv(src)

def split_aug(row):
    augids = str(row.get("augmentIds") or "").split("|") if pd.notna(row.get("augmentIds")) else []
    augnames = str(row.get("augmentNames") or "").split("|") if pd.notna(row.get("augmentNames")) else []
    return augnames if any(a.strip() for a in augnames) else augids

rows = []
for _, r in df.iterrows():
    champ = r.get("championName")
    placement = r.get("placement")
    for aug in split_aug(r)[:3]:
        a = str(aug).strip()
        if a:
            rows.append({"champion": champ, "augment": a, "placement": placement})

long = pd.DataFrame(rows)
agg = (long.groupby(["champion","augment"], as_index=False)
            .agg(games=("placement","count"),
                 avg_placement=("placement","mean")))
agg.to_csv("all_champions_augment_ranks.csv", index=False)
print("wrote all_champions_augment_ranks.csv", len(agg))
