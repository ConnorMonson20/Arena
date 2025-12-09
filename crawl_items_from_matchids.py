#!/usr/bin/env python3
import os, sys, csv, time, argparse, requests

FIELDS = ["matchId","puuid","championName","placement","itemIds"]


def load_written_match_ids(out_csv):
    """
    If the output CSV already exists, load matchIds so we can resume without reprocessing.
    """
    seen = set()
    if not os.path.exists(out_csv):
        return seen
    try:
        with open(out_csv, newline="", encoding="utf-8") as f:
            r = csv.DictReader(f)
            for row in r:
                mid = (row.get("matchId") or "").strip()
                if mid:
                    seen.add(mid)
    except Exception as e:
        print(f"[warn] failed to read existing {out_csv}: {e}")
    return seen


def fetch_match(mid, region, api_key, sleep_on_429=2):
    url = f"https://{region}.api.riotgames.com/lol/match/v5/matches/{mid}"
    try:
        r = requests.get(url, headers={"X-Riot-Token": api_key}, timeout=20)
        if r.status_code == 200:
            return r.json(), 200
        if r.status_code == 429:
            retry = int(r.headers.get("Retry-After", sleep_on_429))
            time.sleep(retry)
            return None, 429
        return None, r.status_code
    except Exception as e:
        print(f"\nERR {mid}: {e}")
        return None, -1


def extract_rows(j):
    rows = []
    info = (j or {}).get("info", {})
    meta = (j or {}).get("metadata", {})
    mid = meta.get("matchId", "")
    qid = info.get("queueId")
    parts = info.get("participants", []) or []
    if qid != 1700:
        return rows, qid, 0
    for p in parts:
        rows.append({
            "matchId": mid,
            "puuid": p.get("puuid",""),
            "championName": p.get("championName",""),
            "placement": p.get("placement",""),
            "itemIds": "|".join(str(p.get(f"item{i}", 0)) for i in range(7))
        })
    return rows, qid, len(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-list", required=True)
    ap.add_argument("--region", default="americas")
    ap.add_argument("--out-csv", required=True)
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--api-key")
    ap.add_argument("--log-every", type=int, default=50)
    args = ap.parse_args()

    key = args.api_key or os.getenv("RIOT_API_KEY")
    if not key:
        print("Provide --api-key or set RIOT_API_KEY")
        sys.exit(1)

    match_ids = [ln.strip() for ln in open(args.match_list, encoding="utf-8") if ln.strip()]
    total = len(match_ids)
    if total == 0:
        print("match list is empty")
        sys.exit(1)

    already = load_written_match_ids(args.out_csv)
    mode = "a" if already else "w"
    print(f"Resuming crawl: skipping {len(already):,} already written; total {total:,}" if already else f"Crawling {total:,} matches -> {args.out_csv}")
    written = len(already)
    with open(args.out_csv, mode, newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=FIELDS)
        if not already:
            wr.writeheader(); f.flush(); os.fsync(f.fileno())

        for i, mid in enumerate(match_ids, 1):
            if mid in already:
                continue
            pct = (i / total) * 100
            sys.stdout.write(f"\rProgress: {pct:6.2f}% ({i}/{total})  rows:{written}")
            sys.stdout.flush()

            j, code = fetch_match(mid, args.region, key)
            if code == 200 and j:
                rows, qid, n_parts = extract_rows(j)
                if qid != 1700:
                    if i % args.log_every == 0:
                        print(f"\nSKIP {mid} queueId={qid} (not 1700)")
                elif rows:
                    wr.writerows(rows)
                    written += len(rows)
                    f.flush(); os.fsync(f.fileno())
                else:
                    if i % args.log_every == 0:
                        print(f"\nWARN {mid} arena match but 0 rows extracted")
            elif code in (401, 403):
                print(f"\nAUTH {mid}: HTTP {code} (key invalid/expired). Regenerate key and re-run.")
                time.sleep(args.sleep)
            elif code == 429:
                pass  # slept in fetch
            else:
                if i % args.log_every == 0:
                    print(f"\nWARN {mid}: HTTP {code}")

            time.sleep(args.sleep)

    print(f"\nDone. Rows written: {written}")


if __name__ == "__main__":
    main()
