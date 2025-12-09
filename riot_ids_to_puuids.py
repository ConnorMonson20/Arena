#!/usr/bin/env python3
import os, sys, csv, time, requests

REGION = "americas"
API = f"https://{REGION}.api.riotgames.com/riot/account/v1/accounts/by-riot-id"

def main(in_path, out_csv):
    key = os.environ.get("RIOT_API_KEY")
    if not key: sys.exit("Set RIOT_API_KEY")
    headers = {"X-Riot-Token": key}
    seen = set()
    rows = []
    with open(in_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "#" not in line: continue
            name, tag = line.split("#", 1)
            url = f"{API}/{requests.utils.quote(name)}/{requests.utils.quote(tag)}"
            for attempt in range(3):
                r = requests.get(url, headers=headers)
                if r.status_code == 429:
                    time.sleep(2.5)
                    continue
                if r.status_code != 200:
                    break
                data = r.json()
                puuid = data.get("puuid")
                if puuid and puuid not in seen:
                    seen.add(puuid)
                    rows.append({"riot_id": f"{name}#{tag}", "puuid": puuid})
                break
            time.sleep(0.1)
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["riot_id","puuid"])
        w.writeheader()
        w.writerows(rows)

if __name__ == "__main__":
    in_path = sys.argv[1] if len(sys.argv)>1 else "arenasweats_names"
    out_csv = sys.argv[2] if len(sys.argv)>2 else "seed_puuids.csv"
    main(in_path, out_csv)
