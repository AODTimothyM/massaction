#!/usr/bin/env python3
"""Load FAKE demo voters around Worcester so you can try the app before the real list arrives.

    .venv/bin/python scripts/demo_data.py demo.csv && flask --app massaction import-voters demo.csv

Every name and address here is made up.
"""
import csv
import random
import sys

FIRST = ["Ana", "Ben", "Carla", "Dev", "Elena", "Frank", "Grace", "Hector", "Ivy", "Jamal", "Kim", "Luis",
         "Maya", "Nate", "Olga", "Priya", "Quinn", "Rosa", "Sam", "Tariq", "Uma", "Victor", "Wen", "Yusuf"]
LAST = ["Alvarez", "Brennan", "Chen", "Doyle", "Estrada", "Fitzgerald", "Gomez", "Haddad", "Ibrahim", "Jones",
        "Kowalski", "Lopez", "Murphy", "Nguyen", "Oliveira", "Patel", "Quinn", "Rivera", "Santos", "Tran"]
# (street, lat0, lng0, dlat, dlng) — rough street lines near Main South, Worcester
STREETS = [("Main St", 42.2550, -71.8140, 0.0040, 0.0020), ("Charlton St", 42.2530, -71.8170, 0.0010, 0.0030),
           ("Beacon St", 42.2575, -71.8105, 0.0035, 0.0012), ("Kilby St", 42.2512, -71.8190, 0.0008, 0.0028),
           ("Cambridge St", 42.2485, -71.8150, 0.0006, 0.0045), ("Gardner St", 42.2540, -71.8205, 0.0030, 0.0008)]
PARTIES = ["D"] * 4 + ["U"] * 5 + ["R"] * 2 + ["G", "L"]


def main(path, n=600):
    rnd = random.Random(7)
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Voter ID Number", "First Name", "Last Name", "Date of Birth", "Party Affiliation",
                    "Residential Address Street Number", "Residential Address Street Name",
                    "Residential Address Apartment Number", "City/Town", "Residential Address Zip Code",
                    "Ward", "Precinct", "Phone", "Latitude", "Longitude"])
        for i in range(n):
            st, lat0, lng0, dlat, dlng = rnd.choice(STREETS)
            num = rnd.randint(1, 120)
            t = num / 120
            w.writerow([f"DEMO{i:05d}", rnd.choice(FIRST), rnd.choice(LAST),
                        f"{rnd.randint(1,12):02d}/{rnd.randint(1,28):02d}/{rnd.randint(1945, 2006)}",
                        rnd.choice(PARTIES), num, st, rnd.choice(["", "", "", "1", "2", "3"]), "Worcester",
                        "01610", rnd.choice(["8", "9"]), rnd.choice(["1", "2", "3"]),
                        f"508555{rnd.randint(1000, 9999)}" if rnd.random() < .45 else "",
                        round(lat0 + dlat * t + (0.00008 if num % 2 else -0.00008), 6),
                        round(lng0 + dlng * t, 6)])
    print(f"Wrote {n} fake voters to {path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo.csv")
