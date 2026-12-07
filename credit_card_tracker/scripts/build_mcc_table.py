"""Rebuild tracker/data/mcc_codes.csv from the iso18245 package data (MIT).

Usage: python scripts/build_mcc_table.py <path-to-iso18245/data> tracker/data/mcc_codes.csv
Descriptions prefer Visa, then Mastercard, ISO, Amex wording.
"""
import csv, sys, os
src = sys.argv[1]; out = sys.argv[2]
def load(name, col="DESCRIPTION"):
    d = {}
    with open(os.path.join(src, name), newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d[r["MCC"].strip().zfill(4)] = r[col].strip()
    return d
visa, mc, amex, iso = load("visa_list.csv"), load("mastercard_list.csv"), load("amex_list.csv"), load("iso18245_official_list.csv")
ranges = []
with open(os.path.join(src, "iso18245_ranges.csv"), newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        ranges.append((int(r["MCC START"]), int(r["MCC END"]), r["DESCRIPTION"].strip()))
codes = sorted(set(visa) | set(mc) | set(iso) | set(amex))
with open(out, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["mcc", "description", "range"])
    for c in codes:
        desc = visa.get(c) or mc.get(c) or iso.get(c) or amex.get(c)
        n = int(c)
        if 3000 <= n <= 3350:
            rng = "Airlines"
        elif 3351 <= n <= 3500:
            rng = "Car rental agencies"
        elif 3501 <= n <= 3999:
            rng = "Lodging (hotels, motels, resorts)"
        else:
            rng = next((d for a, b, d in ranges if a <= n <= b), "")
        w.writerow([c, desc, rng])
print(len(codes))
