#!/usr/bin/env python3
"""Add map coordinates to voters using the free U.S. Census batch geocoder.

Geocodes one address per household (not per voter), 1,000 at a time.
Only street addresses are sent to the Census Bureau — never names or voter IDs.

    .venv/bin/python scripts/geocode.py            # all voters missing coordinates
    .venv/bin/python scripts/geocode.py --limit 2000
"""
import argparse
import csv
import io
import os
import sqlite3
import sys
import time
import urllib.request
import uuid

URL = "https://geocoding.geo.census.gov/geocoder/locations/addressbatch"
BATCH = 1000


def default_db():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.environ.get("MASSACTION_DB", os.path.join(here, "instance", "massaction.sqlite3"))


def post_batch(rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    for r in rows:
        w.writerow(r)
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"benchmark\"\r\n\r\nPublic_AR_Current\r\n"
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"addressFile\"; filename=\"a.csv\"\r\n"
        f"Content-Type: text/csv\r\n\r\n{buf.getvalue()}\r\n--{boundary}--\r\n"
    ).encode()
    req = urllib.request.Request(URL, data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=600) as resp:
        text = resp.read().decode("utf-8", errors="replace")
    out = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) >= 6 and row[2] == "Match" and "," in row[5]:
            lon, lat = row[5].split(",")
            out[row[0]] = (float(lat), float(lon))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=default_db())
    ap.add_argument("--limit", type=int, default=0, help="max households this run")
    ap.add_argument("--state", default="MA")
    args = ap.parse_args()

    db = sqlite3.connect(args.db)
    homes = db.execute(
        """SELECT household_key, MIN(street_number), MIN(street_name), MIN(city), MIN(zip)
           FROM voters WHERE lat IS NULL AND street_name IS NOT NULL
           GROUP BY household_key""").fetchall()
    if args.limit:
        homes = homes[:args.limit]
    print(f"{len(homes)} households to geocode")
    found = 0
    for i in range(0, len(homes), BATCH):
        chunk = homes[i:i + BATCH]
        rows = [[str(n), f"{h[1] or ''} {h[2] or ''}".strip(), h[3] or "", args.state, h[4] or ""]
                for n, h in enumerate(chunk)]
        for attempt in range(3):
            try:
                res = post_batch(rows)
                break
            except Exception as e:  # network hiccups are common on big batches
                print(f"  batch failed ({e}); retrying…", file=sys.stderr)
                time.sleep(10 * (attempt + 1))
        else:
            print("  giving up on this batch", file=sys.stderr)
            continue
        for n, (lat, lng) in res.items():
            db.execute("UPDATE voters SET lat = ?, lng = ? WHERE household_key = ?", (lat, lng, chunk[int(n)][0]))
        db.commit()
        found += len(res)
        print(f"  {min(i + BATCH, len(homes))}/{len(homes)} sent, {found} matched")
    print(f"Done. {found} households now on the map.")


if __name__ == "__main__":
    main()
