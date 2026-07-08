"""
Core measurement pipeline (same math as the CLI prototype, refactored to
work on in-memory image bytes and a long-lived model instance).

MediaPipe >= 0.10.30 removed the legacy `mp.solutions` API — this uses
the current Tasks API (PoseLandmarker with segmentation output).
"""

import os
import threading
import urllib.request

import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

from app.config import settings

L_SHOULDER, R_SHOULDER = 11, 12
L_ELBOW, R_ELBOW = 13, 14
L_WRIST, R_WRIST = 15, 16
L_HIP, R_HIP = 23, 24
L_ANKLE, R_ANKLE = 27, 28
MASK_THRESH = 0.5


class PipelineNotReady(RuntimeError):
    """Raised when the pose model could not be loaded."""


class PersonNotDetected(ValueError):
    """Raised when no full body is found in an image."""


class MeasurementPipeline:
    """Long-lived service: load the pose model once, measure many times.

    PoseLandmarker instances are not guaranteed thread-safe, so detection
    is guarded by a lock. For higher throughput run more worker processes
    (uvicorn --workers N), not more threads.
    """

    def __init__(self):
        self._landmarker = None
        self._lock = threading.Lock()
        self._load_error: str | None = None

    # ---------------- model lifecycle ----------------

    def ensure_ready(self):
        if self._landmarker is not None:
            return
        try:
            path = settings.POSE_MODEL_PATH
            if not os.path.exists(path):
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                urllib.request.urlretrieve(settings.POSE_MODEL_URL, path)
            options = mp_vision.PoseLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_path=path),
                running_mode=mp_vision.RunningMode.IMAGE,
                output_segmentation_masks=True,
            )
            self._landmarker = mp_vision.PoseLandmarker.create_from_options(options)
            self._load_error = None
        except Exception as e:  # noqa: BLE001 — surface any load failure as 503
            self._load_error = str(e)
            raise PipelineNotReady(f"Pose model unavailable: {e}") from e

    @property
    def ready(self) -> bool:
        return self._landmarker is not None

    @property
    def load_error(self) -> str | None:
        return self._load_error

    # ---------------- image analysis ----------------

    def _analyze(self, image_bytes: bytes, label: str):
        img = cv2.imdecode(np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            raise PersonNotDetected(f"{label}: file is not a decodable image.")
        h, w = img.shape[:2]

        mp_img = mp.Image(
            image_format=mp.ImageFormat.SRGB,
            data=cv2.cvtColor(img, cv2.COLOR_BGR2RGB),
        )
        with self._lock:
            res = self._landmarker.detect(mp_img)

        if not res.pose_landmarks or not res.segmentation_masks:
            raise PersonNotDetected(
                f"{label}: no person detected. Ensure the full body is visible "
                "against a plain background with good lighting."
            )

        lm = np.array([[p.x * w, p.y * h] for p in res.pose_landmarks[0]])
        mask = (res.segmentation_masks[0].numpy_view() > MASK_THRESH).astype(np.uint8)

        # Guard: head and feet must be inside the frame, otherwise the
        # height-based scale is wrong and every measurement is garbage.
        rows = np.where(mask.any(axis=1))[0]
        if len(rows) == 0 or rows[0] < 3 or rows[-1] > h - 4:
            raise PersonNotDetected(
                f"{label}: body appears cut off at the top or bottom of the "
                "frame. Step back so the whole body is visible with a margin."
            )
        return lm, mask, (rows[0], rows[-1])

    # ---------------- geometry helpers ----------------

    @staticmethod
    def _torso_width_at_row(mask, row, center_x):
        row = int(np.clip(row, 0, mask.shape[0] - 1))
        xs = np.where(mask[row] > 0)[0]
        if len(xs) == 0:
            return 0.0
        runs = np.split(xs, np.where(np.diff(xs) > 1)[0] + 1)
        cx = int(center_x)
        best = min(
            runs,
            key=lambda r: 0 if (r[0] <= cx <= r[-1]) else min(abs(r[0] - cx), abs(r[-1] - cx)),
        )
        return float(best[-1] - best[0] + 1)

    @staticmethod
    def _ellipse_circumference(width_cm, depth_cm):
        a, b = width_cm / 2.0, depth_cm / 2.0
        return float(np.pi * (3 * (a + b) - np.sqrt((3 * a + b) * (a + 3 * b))))

    # ---------------- public API ----------------

    def measure(self, front_bytes: bytes, side_bytes: bytes, height_cm: float) -> dict:
        if not self.ready:
            self.ensure_ready()

        f_lm, f_mask, (f_top, f_bot) = self._analyze(front_bytes, "front photo")
        s_lm, s_mask, (s_top, s_bot) = self._analyze(side_bytes, "side photo")

        f_scale = height_cm / (f_bot - f_top)
        s_scale = height_cm / (s_bot - s_top)

        shoulder_y = (f_lm[L_SHOULDER, 1] + f_lm[R_SHOULDER, 1]) / 2
        hip_y = (f_lm[L_HIP, 1] + f_lm[R_HIP, 1]) / 2
        torso_cx = (f_lm[L_HIP, 0] + f_lm[R_HIP, 0]) / 2
        torso_len = hip_y - shoulder_y
        if torso_len <= 0:
            raise PersonNotDetected("front photo: pose looks invalid (torso not upright).")

        bust_y = shoulder_y + 0.30 * torso_len

        lo, hi = int(shoulder_y + 0.45 * torso_len), int(shoulder_y + 0.80 * torso_len)
        waist_y, waist_w = min(
            ((y, self._torso_width_at_row(f_mask, y, torso_cx)) for y in range(lo, hi)),
            key=lambda t: t[1] if t[1] > 0 else 1e9,
        )
        lo2 = int(hip_y)
        hi2 = max(int(hip_y + 0.15 * (f_bot - hip_y)), lo2 + 1)
        _, hip_w = max(
            ((y, self._torso_width_at_row(f_mask, y, torso_cx)) for y in range(lo2, hi2)),
            key=lambda t: t[1],
        )
        bust_w = self._torso_width_at_row(f_mask, int(bust_y), torso_cx)

        def to_side_row(front_row):
            frac = (front_row - f_top) / (f_bot - f_top)
            return int(s_top + frac * (s_bot - s_top))

        s_cx = s_mask.shape[1] / 2
        bust_d = self._torso_width_at_row(s_mask, to_side_row(int(bust_y)), s_cx)
        waist_d = self._torso_width_at_row(s_mask, to_side_row(int(waist_y)), s_cx)
        hip_d = self._torso_width_at_row(s_mask, to_side_row(int(hip_y)), s_cx)

        def dist(a, b):
            return float(np.linalg.norm(f_lm[a] - f_lm[b]))

        ankle_y = (f_lm[L_ANKLE, 1] + f_lm[R_ANKLE, 1]) / 2

        return {
            "bust_circumference": round(self._ellipse_circumference(bust_w * f_scale, bust_d * s_scale), 1),
            "waist_circumference": round(self._ellipse_circumference(waist_w * f_scale, waist_d * s_scale), 1),
            "hip_circumference": round(self._ellipse_circumference(hip_w * f_scale, hip_d * s_scale), 1),
            "shoulder_width": round(dist(L_SHOULDER, R_SHOULDER) * f_scale, 1),
            "arm_length": round((dist(L_SHOULDER, L_ELBOW) + dist(L_ELBOW, L_WRIST)) * f_scale, 1),
            "dress_length_shoulder_to_ankle": round((ankle_y - shoulder_y) * f_scale, 1),
        }


# Module-level singleton, initialized at app startup
pipeline = MeasurementPipeline()
