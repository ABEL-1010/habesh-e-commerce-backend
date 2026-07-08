"""Correction layer + size recommendation.

Loads the joblib models produced by train_correction.py. If they aren't
present yet (early days, before you've collected ground truth), the API
still works — it returns raw estimates with corrected=False so the
frontend can show a wider confidence hint.
"""

import os

import numpy as np

from app.config import settings

TARGETS = ["bust", "waist", "hip", "shoulder", "arm", "dress_len"]

# Map pipeline output keys -> correction feature names
RAW_KEY = {
    "bust": "bust_circumference",
    "waist": "waist_circumference",
    "hip": "hip_circumference",
    "shoulder": "shoulder_width",
    "arm": "arm_length",
    "dress_len": "dress_length_shoulder_to_ankle",
}


class CorrectionService:
    def __init__(self):
        self._models: dict = {}
        self.load()

    def load(self):
        self._models = {}
        d = settings.CORRECTION_MODEL_DIR
        if not os.path.isdir(d):
            return
        try:
            import joblib
        except ImportError:
            return
        for t in TARGETS:
            p = os.path.join(d, f"correction_{t}.joblib")
            if os.path.exists(p):
                self._models[t] = joblib.load(p)

    @property
    def available(self) -> bool:
        return len(self._models) == len(TARGETS)

    def apply(self, raw: dict, height_cm: float, weight_kg: float | None, sex: str | None) -> dict:
        """Return corrected measurements, or raw ones if models are absent."""
        if not self.available:
            return {**{RAW_KEY[t]: raw[RAW_KEY[t]] for t in TARGETS}}

        row = {
            "height_cm": height_cm,
            "weight_kg": weight_kg if weight_kg is not None else -1.0,
            "sex_f": int(str(sex or "f").lower().startswith("f")),
        }
        for t in TARGETS:
            row[f"raw_{t}"] = raw[RAW_KEY[t]]

        out = {}
        for t in TARGETS:
            bundle = self._models[t]
            X = np.array([[row.get(f, -1.0) for f in bundle["features"]]])
            out[RAW_KEY[t]] = round(float(bundle["model"].predict(X)[0]), 1)
        return out


# --------------------------------------------------------------------------
# Size chart — adjust to your actual habesha kemis grading. Circumferences
# in cm; a size fits if bust/waist/hip all fall at or under its limits.
# --------------------------------------------------------------------------
SIZE_CHART = [
    {"size": "XS", "bust": 84, "waist": 66, "hip": 90},
    {"size": "S", "bust": 90, "waist": 72, "hip": 96},
    {"size": "M", "bust": 96, "waist": 78, "hip": 102},
    {"size": "L", "bust": 104, "waist": 86, "hip": 110},
    {"size": "XL", "bust": 112, "waist": 94, "hip": 118},
    {"size": "XXL", "bust": 122, "waist": 104, "hip": 128},
]


def recommend_size(bust: float, waist: float, hip: float) -> dict:
    for entry in SIZE_CHART:
        if bust <= entry["bust"] and waist <= entry["waist"] and hip <= entry["hip"]:
            # Which measurement decides the size (useful UX detail)
            driver = max(
                ("bust", bust / entry["bust"]),
                ("waist", waist / entry["waist"]),
                ("hip", hip / entry["hip"]),
                key=lambda t: t[1],
            )[0]
            return {"recommended_size": entry["size"], "driven_by": driver}
    return {"recommended_size": "custom", "driven_by": "measurements exceed chart — made-to-measure"}


correction = CorrectionService()
