#!/usr/bin/env python3
import os, sys, csv, time, requests

def main(in_path, out_csv, region="americas"):
    api = f"https://{region}.api.riotgames.com/riot/account/v1/accounts/by-riot-id"
    key = os.environ.get("RIOT_API_KEY")
    if not key: sys.exit("Set RIOT_API_KEY")
    headers = {"X-Riot-Token": key}
    seen = set()
    resolved = 0
    out_path = out_csv
    with open(out_path, "w", newline="", encoding="utf-8") as out_f:
        w = csv.DictWriter(out_f, fieldnames=["riot_id","puuid"])
        w.writeheader()
        with open(in_path, encoding="utf-8") as f:
            lines = [l.strip() for l in f if l.strip() and "#" in l.strip() and not l.strip().startswith("#")]
        total = len(lines)
        for i, line in enumerate(lines, 1):
            name, tag = line.split("#", 1)
            url = f"{api}/{requests.utils.quote(name)}/{requests.utils.quote(tag)}"
            for attempt in range(3):
                try:
                    r = requests.get(url, headers=headers, timeout=10)
                except requests.RequestException:
                    time.sleep(1)
                    continue
                if r.status_code == 429:
                    time.sleep(2.5)
                    continue
                if r.status_code != 200:
                    break
                data = r.json()
                puuid = data.get("puuid")
                if puuid and puuid not in seen:
                    seen.add(puuid)
                    w.writerow({"riot_id": f"{name}#{tag}", "puuid": puuid})
                    out_f.flush()
                    resolved += 1
                break
            if i % 25 == 0 or i == total:
                print(f"{i}/{total} looked up, {resolved} resolved", flush=True)
            time.sleep(0.1)

if __name__ == "__main__":
    in_path = sys.argv[1] if len(sys.argv)>1 else "arenasweats_names"
    out_csv = sys.argv[2] if len(sys.argv)>2 else "seed_puuids.csv"
    region = sys.argv[3] if len(sys.argv)>3 else "americas"
    main(in_path, out_csv, region)
