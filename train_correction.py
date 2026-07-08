"""Train the correction models from tailor ground truth.

Reads the CSV built by collect_ground_truth.py (rows must have the true_*
columns filled in) and trains one small regression model per measurement.
Writes models/correction/correction_<target>.joblib in exactly the bundle
format app/correction.py expects: {"features": [...], "model": ...}.

The API flips to corrected=True only when all six files exist, so this
script refuses to write a partial set.

Usage:
    python train_correction.py                     # data/ground_truth.csv
    python train_correction.py --csv other.csv --dry-run

After training, restart the API (or call correction.load() via an admin
endpoint) and /health should report correction_models_loaded: true.
"""

import argparse
import csv
import os
from datetime import date

import joblib
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.model_selection import KFold, LeaveOneOut, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.correction import TARGETS

# Must be a subset of the keys app/correction.py builds at predict time:
# height_cm, weight_kg, sex_f, raw_<target> (missing weight is -1.0 there too).
def features_for(target: str) -> list[str]:
    return ["height_cm", "weight_kg", "sex_f", f"raw_{target}"]


MIN_ROWS = 10  # below this, a trained model is worse than no model


def load_rows(path: str) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = []
        for i, r in enumerate(reader, start=2):  # 2 = first data line in the file
            try:
                row = {
                    "height_cm": float(r["height_cm"]),
                    # -1.0 sentinel for missing weight, matching correction.apply
                    "weight_kg": float(r["weight_kg"]) if r.get("weight_kg", "").strip() else -1.0,
                    "sex_f": int(str(r.get("sex") or "f").lower().startswith("f")),
                }
            except (KeyError, ValueError) as e:
                print(f"  line {i}: skipped (bad height/weight: {e})")
                continue
            for t in TARGETS:
                for col in (f"raw_{t}", f"true_{t}"):
                    v = (r.get(col) or "").strip()
                    row[col] = float(v) if v else None
            rows.append(row)
    return rows


def train_target(target: str, rows: list[dict]):
    """Returns (bundle, report) or (None, reason)."""
    feats = features_for(target)
    usable = [r for r in rows if r[f"raw_{target}"] is not None
              and r[f"true_{target}"] is not None]
    n = len(usable)
    if n < MIN_ROWS:
        return None, f"only {n} usable rows (need >= {MIN_ROWS})"

    X = np.array([[r[f] for f in feats] for r in usable])
    y = np.array([r[f"true_{target}"] for r in usable])
    raw = np.array([r[f"raw_{target}"] for r in usable])

    model = make_pipeline(StandardScaler(), Ridge(alpha=1.0))

    # Cross-validated error estimate: what to expect on *new* people.
    cv = LeaveOneOut() if n < 40 else KFold(n_splits=5, shuffle=True, random_state=0)
    pred = cross_val_predict(model, X, y, cv=cv)
    mae_raw = float(np.mean(np.abs(raw - y)))
    mae_corrected = float(np.mean(np.abs(pred - y)))

    model.fit(X, y)
    bundle = {
        "features": feats,
        "model": model,
        "n_samples": n,
        "cv_mae_cm": round(mae_corrected, 2),
        "trained_on": date.today().isoformat(),
    }
    report = {"n": n, "mae_raw": mae_raw, "mae_corrected": mae_corrected}
    return bundle, report


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--csv", default="data/ground_truth.csv")
    ap.add_argument("--out-dir", default="models/correction")
    ap.add_argument("--dry-run", action="store_true",
                    help="report accuracy but write no files")
    args = ap.parse_args()

    if not os.path.exists(args.csv):
        raise SystemExit(f"CSV not found: {args.csv} — run collect_ground_truth.py first.")

    rows = load_rows(args.csv)
    print(f"Loaded {len(rows)} rows from {args.csv}\n")

    bundles, failures = {}, {}
    print(f"{'target':<12} {'n':>4} {'raw MAE':>9} {'corrected MAE':>15}")
    for t in TARGETS:
        bundle, info = train_target(t, rows)
        if bundle is None:
            failures[t] = info
            print(f"{t:<12} skipped: {info}")
        else:
            bundles[t] = bundle
            arrow = "better" if info["mae_corrected"] < info["mae_raw"] else "WORSE — need more data"
            print(f"{t:<12} {info['n']:>4} {info['mae_raw']:>7.2f}cm {info['mae_corrected']:>13.2f}cm  ({arrow})")

    if failures:
        raise SystemExit(
            f"\nNot writing models — the API needs all {len(TARGETS)} and "
            f"{len(failures)} failed: {', '.join(failures)}. Collect more rows."
        )
    if args.dry_run:
        print("\nDry run — no files written.")
        return

    os.makedirs(args.out_dir, exist_ok=True)
    for t, bundle in bundles.items():
        path = os.path.join(args.out_dir, f"correction_{t}.joblib")
        joblib.dump(bundle, path)
        print(f"wrote {path}")
    print("\nDone. Restart the API and check /api/v1/health for "
          "correction_models_loaded: true.")


if __name__ == "__main__":
    main()
