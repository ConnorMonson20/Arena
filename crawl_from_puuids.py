#!/usr/bin/env python3
"""
crawl_from_puuids.py
Seed the Arena crawler directly with a CSV of PUUIDs.

Expected input CSV (default: seed_puuids.csv):
- Columns: riot_id (optional), puuid (required)

Usage example:
  python crawl_from_puuids.py \
    --seeds-csv seed_puuids.csv \
    --region americas \
    --target-matches 40000 \
    --out-csv arena_participants.csv \
    --augment-json augments.json \
    --seen-matches-file seen_match_ids.txt
"""
from __future__ import annotations
import csv
import logging
import sys
import time
import os
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Set

from riot_toolkit import (
    fetch_match,
    puuid_to_recent_match_ids,
    load_augment_map,
    write_participants_csv,
    write_items_csv,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)

VALID_REGIONS = {"americas", "europe", "asia"}

# -------------------------------
# ✅ Duplicate checker utilities
# -------------------------------
def load_seen_matches(seen_file: Path, resume_csv: Path | None) -> Set[str]:
    seen: Set[str] = set()
    if seen_file.exists():
        with seen_file.open("r", encoding="utf-8") as f:
            for line in f:
                mid = (line.strip())
                if mid:
                    seen.add(mid)

    if resume_csv and resume_csv.exists():
        try:
            with resume_csv.open("r", encoding="utf-8", newline="") as f:
                r = csv.DictReader(f)
                if "matchId" not in (r.fieldnames or []):
                    logging.warning("--resume-from-csv provided but no 'matchId' column found in %s", resume_csv)
                else:
                    for row in r:
                        m = (row.get("matchId") or "").strip()
                        if m:
                            seen.add(m)
        except Exception as e:
            logging.warning("Failed to pre-seed from %s: %s", resume_csv, e)
    return seen


class SeenWriter:
    """Buffered append of matchIds to disk (reduces I/O)."""
    def __init__(self, path: Path, flush_every: int = 50):
        self.path = path
        self.flush_every = flush_every
        self.buf: list[str] = []
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def add(self, match_id: str):
        self.buf.append(match_id)
        if len(self.buf) >= self.flush_every:
            self.flush()

    def flush(self):
        if not self.buf:
            return
        with self.path.open("a", encoding="utf-8") as f:
            for mid in self.buf:
                f.write(mid + "\n")
        self.buf.clear()


@dataclass
class State:
    region: str
    out_csv: Path
    augment_map_path: Path
    seen_matches: Set[str] = field(default_factory=set)
    seen_puuids: Set[str] = field(default_factory=set)


def read_seed_puuids(csv_path: Path) -> List[str]:
    puuids = []
    with csv_path.open(newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            p = (row.get("puuid") or "").strip()
            if p:
                puuids.append(p)
    return puuids


def render_progress(written_matches: int, target_matches: int) -> None:
    """Lightweight console progress bar for long crawls (arena matches written)."""
    if target_matches and target_matches > 0:
        pct = min(100.0, 100.0 * written_matches / target_matches)
        sys.stdout.write(
            f"\rProgress: {written_matches:,}/{target_matches:,} arena matches written "
            f"({pct:5.1f}%)"
        )
    else:
        sys.stdout.write(f"\rProgress: {written_matches:,} arena matches written")
    sys.stdout.flush()


def is_arena_match(payload: dict, patch_prefixes: list[str] | None = None) -> bool:
    try:
        info = payload["info"]
        if not (info.get("queueId") == 1700 or info.get("gameMode") == "CHERRY"):
            return False
        return True
    except Exception:
        return False


def _extract_aug_ids(p: dict) -> List[int]:
    arr = p.get("playerAugmentIds")
    if isinstance(arr, list) and any(arr):
        return [int(x) for x in arr if isinstance(x, (int, float)) and int(x) > 0]
    ids = []
    for i in range(1, 7):
        v = p.get(f"playerAugment{i}")
        if isinstance(v, (int, float)) and int(v) > 0:
            ids.append(int(v))
    return ids


def extract_participant_rows(payload: dict, augment_map: Dict[int, str]) -> List[dict]:
    info = payload["info"]
    match_id = payload.get("metadata", {}).get("matchId")
    game_version = info.get("gameVersion")
    # Derive a simple patch string from gameVersion, e.g. "14.5.123.456" -> "14.5"
    patch = ""
    if isinstance(game_version, str):
        parts = game_version.split(".")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            patch = f"{parts[0]}.{parts[1]}"

    rows = []
    for p in info.get("participants", []):
        aug_ids = _extract_aug_ids(p)
        aug_names = [augment_map.get(int(a), str(a)) for a in aug_ids]
        # Collect item ids from item0..item6
        items = [str(p.get(f"item{i}", 0) or 0) for i in range(7)]
        rows.append({
            "matchId": match_id,
            "gameCreation": info.get("gameCreation"),
            "gameVersion": game_version,
            "patch": patch,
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
            "itemIds": "|".join(items),
        })
    return rows


def crawl_from_puuids(
    seeds_csv: Path,
    region: str,
    target_matches: int,
    *,
    out_csv: Path,
    items_out_csv: Path,
    augment_json: Path,
    seen_matches_file: Path,
    resume_from_csv: Path | None,
    report_duplicates: bool,
    patch_prefixes: list[str] | None = None,
):
    region = region.lower()
    if region not in VALID_REGIONS:
        raise SystemExit(f"--region must be one of {sorted(VALID_REGIONS)}")

    seed_puuids = read_seed_puuids(seeds_csv)
    if not seed_puuids:
        raise SystemExit("No PUUIDs found in seeds CSV (expected a 'puuid' column).")

    # Load augment map & state
    st = State(region=region, out_csv=out_csv, augment_map_path=augment_json)
    augment_map = load_augment_map(augment_json)

    # Load seen matches (file + optional resume CSV)
    st.seen_matches = load_seen_matches(seen_matches_file, resume_from_csv)
    seen_writer = SeenWriter(seen_matches_file, flush_every=50)
    logging.info("[init] loaded %d seen matches.", len(st.seen_matches))

    q = deque(seed_puuids)
    total_candidates = 0
    total_duplicates = 0
    arena_matches_written = 0
    next_checkpoint = (
        max(500, target_matches // 10) if target_matches and target_matches > 0 else 0
    )
    last_progress = time.time()

    while (target_matches <= 0 or len(st.seen_matches) < target_matches) and q:
        puuid = q.popleft()
        if puuid in st.seen_puuids:
            continue
        st.seen_puuids.add(puuid)

        match_ids = puuid_to_recent_match_ids(st.region, puuid, count=60)
        if not match_ids:
            continue

        # de-dupe early
        unique_ids = []
        for mid in match_ids:
            total_candidates += 1
            if mid in st.seen_matches:
                total_duplicates += 1
                continue
            unique_ids.append(mid)

        if report_duplicates:
            # In report-only mode we don't fetch; continue to expand queue minimally
            logging.info("[dry-run] puuid=%s candidates=%d dup=%d unique=%d",
                         puuid[:12], len(match_ids), len(match_ids) - len(unique_ids), len(unique_ids))
            # still expand PUUIDs from the first unique match to sample graph breadth
            # (no network calls here to keep it dry)
            continue

        for mid in unique_ids:
            # Double-check safety
            if mid in st.seen_matches:
                continue

            payload = fetch_match(st.region, mid)
            # Mark any result as seen (even non-Arena) so we never re-try
            st.seen_matches.add(mid)
            seen_writer.add(mid)

            if not payload or not is_arena_match(payload, patch_prefixes=None):
                continue

            rows = extract_participant_rows(payload, augment_map)
            if rows:
                if patch_prefixes:
                    rows = [
                        r for r in rows
                        if r.get("patch") and any(str(r["patch"]).startswith(pref) for pref in patch_prefixes)
                    ]
                write_participants_csv(st.out_csv, rows)
                item_rows = [
                    {
                        "matchId": r.get("matchId", ""),
                        "puuid": r.get("puuid", ""),
                        "championName": r.get("championName", ""),
                        "placement": r.get("placement", ""),
                        "itemIds": r.get("itemIds", ""),
                    }
                    for r in rows
                ]
                write_items_csv(items_out_csv, item_rows)
                arena_matches_written += 1

            if not report_duplicates:
                render_progress(arena_matches_written, target_matches)
                if next_checkpoint and arena_matches_written >= next_checkpoint:
                    logging.info(
                        "Checkpoint: %d arena matches written (target %d). Seen IDs: %d",
                        arena_matches_written,
                        target_matches,
                        len(st.seen_matches),
                    )
                    next_checkpoint += max(500, target_matches // 10)

            # periodic heartbeat so progress is visible even during slow batches
            now = time.time()
            if now - last_progress >= 10:
                sys.stdout.write(
                    f"\rProgress: {arena_matches_written:,}/{target_matches:,} arena matches written "
                    f"| queue: {len(q):,} | seen matches: {len(st.seen_matches):,}"
                )
                sys.stdout.flush()
                last_progress = now

            # Expand graph with new PUUIDs from metadata
            for ppu in (payload.get("metadata", {}).get("participants", []) or []):
                if ppu and ppu not in st.seen_puuids:
                    q.append(ppu)

        if target_matches > 0 and arena_matches_written >= target_matches:
            break

    seen_writer.flush()

    if report_duplicates:
        logging.info("[dry-run] total candidates=%d, total duplicates=%d (~%.1f%%)",
                     total_candidates, total_duplicates,
                     100.0 * (total_duplicates / max(1, total_candidates)))
        logging.info("[dry-run] seen matches currently: %d", len(st.seen_matches))
    else:
        logging.info("Finished: wrote %d arena matches (seen IDs: %d; file: %s)",
                     arena_matches_written, len(st.seen_matches), seen_matches_file)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds-csv", default="seed_puuids.csv", help="CSV with column 'puuid' (riot_id optional)")
    ap.add_argument("--region", default="americas", help="Routing region for MatchV5: americas|europe|asia")
    ap.add_argument("--target-matches", type=int, default=40000, help="0 = no cap (run until graph exhaustion)")
    ap.add_argument("--out-csv", default="arena_participants.csv")
    ap.add_argument("--augment-json", default="augments.json")
    ap.add_argument("--seen-matches-file", default="seen_match_ids.txt",
                    help="Path to text file of one matchId per line (used to skip duplicates).")
    ap.add_argument("--resume-from-csv", default=None,
                    help="Optional: seed seen matches by scanning an existing output CSV (column: matchId).")
    ap.add_argument("--report-duplicates", action="store_true",
                    help="Dry-run: report how many candidate matches would be skipped; do not fetch details.")
    ap.add_argument("--patch-prefix", action="append", default=None,
                    help="Only include matches whose derived patch starts with any of these prefixes. Can be repeated.")
    ap.add_argument("--items-out-csv", required=True,
                    help="Required: write per-participant item rows to this CSV (fields: matchId,puuid,championName,placement,itemIds).")

    args = ap.parse_args()

    crawl_from_puuids(
        Path(args.seeds_csv),
        args.region,
        args.target_matches,
        out_csv=Path(args.out_csv),
        items_out_csv=Path(args.items_out_csv),
        augment_json=Path(args.augment_json),
        seen_matches_file=Path(args.seen_matches_file),
        resume_from_csv=(Path(args.resume_from_csv) if args.resume_from_csv else None),
        report_duplicates=bool(args.report_duplicates),
        patch_prefixes=args.patch_prefix,
    )
