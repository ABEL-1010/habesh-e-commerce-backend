"""Append one person's raw pipeline measurements to the ground-truth CSV.

Runs the measurement pipeline directly in-process — the API server does
not need to be running. After each run, fill in that row's true_* columns
with the tailor's tape measurements (cm).

Usage:
    python collect_ground_truth.py front.jpg side.jpg --height-cm 172 \
        --weight-kg 65 --sex f --person-id client_01 --notes "fitted top"

The CSV (data/ground_truth.csv by default) is created with a header row
on first use. One row = one person/photo session.
"""

import argparse
import csv
import os
from datetime import date

from app.correction import RAW_KEY, TARGETS
from app.pipeline import pipeline

HEADER = (
    ["person_id", "date", "height_cm", "weight_kg", "sex"]
    + [f"raw_{t}" for t in TARGETS]
    + [f"true_{t}" for t in TARGETS]
    + ["notes"]
)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("front", help="path to front photo (JPEG/PNG)")
    ap.add_argument("side", help="path to side photo (JPEG/PNG)")
    ap.add_argument("--height-cm", type=float, required=True)
    ap.add_argument("--weight-kg", type=float, default=None)
    ap.add_argument("--sex", choices=["f", "m"], default="f")
    ap.add_argument("--person-id", required=True,
                    help="anonymous id, e.g. client_01 — do not use real names")
    ap.add_argument("--notes", default="")
    ap.add_argument("--csv", default="data/ground_truth.csv")
    args = ap.parse_args()

    with open(args.front, "rb") as f:
        front_bytes = f.read()
    with open(args.side, "rb") as f:
        side_bytes = f.read()

    print("Running measurement pipeline...")
    pipeline.ensure_ready()
    raw = pipeline.measure(front_bytes, side_bytes, args.height_cm)

    row = {
        "person_id": args.person_id,
        "date": date.today().isoformat(),
        "height_cm": args.height_cm,
        "weight_kg": args.weight_kg if args.weight_kg is not None else "",
        "sex": args.sex,
        "notes": args.notes,
    }
    for t in TARGETS:
        row[f"raw_{t}"] = raw[RAW_KEY[t]]
        row[f"true_{t}"] = ""  # fill from the tailor's tape afterwards

    os.makedirs(os.path.dirname(args.csv) or ".", exist_ok=True)
    is_new = not os.path.exists(args.csv)
    with open(args.csv, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEADER)
        if is_new:
            w.writeheader()
        w.writerow(row)

    print(f"\nRaw measurements for '{args.person_id}':")
    for t in TARGETS:
        print(f"  raw_{t:<10} {raw[RAW_KEY[t]]:>7.1f} cm")
    print(f"\nAppended to {args.csv}.")
    print("Now measure the person with a tape and fill in the true_* columns "
          "of this row (open the CSV in Excel or a text editor).")


if __name__ == "__main__":
    main()
