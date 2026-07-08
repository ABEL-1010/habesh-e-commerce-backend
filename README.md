# Body Measurement API (FastAPI)

Photo-based body measurement backend for the habesha dress e-commerce app.

```
React app ──► POST /api/v1/measure (front.jpg, side.jpg, height)
                     │
                     ▼
        MediaPipe PoseLandmarker (loaded once at startup)
                     │  keypoints + segmentation
                     ▼
        geometric estimates ──► correction models (if trained) ──► size chart
                     │
                     ▼
        JSON: measurements + corrected flag + size recommendation
```

## Project layout

```
app/
├── main.py        # FastAPI app, CORS, lifespan (model warmup)
├── config.py      # all settings, overridable via env vars / .env
├── routes.py      # endpoints + upload validation
├── pipeline.py    # MediaPipe Tasks API measurement pipeline (singleton)
├── correction.py  # trained correction layer + size chart
├── schemas.py     # Pydantic response models
└── jobs.py        # SQLite job store for the async endpoint
```

## Run locally (Windows / Git Bash)

```bash
python -m venv venv && source venv/Scripts/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

First startup downloads the pose model (~30 MB) to `models/`. Interactive
docs at http://localhost:8000/docs — you can test uploads from the browser.

## Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/health` | model readiness + correction status |
| POST | `/api/v1/measure` | synchronous, ~1–3 s, main web flow |
| POST | `/api/v1/jobs` | queue job (for slow future SMPL pipeline) |
| GET | `/api/v1/jobs/{id}` | poll job status/result |

### curl example

```bash
curl -X POST http://localhost:8000/api/v1/measure \
  -F "front=@front.jpg" -F "side=@side.jpg" \
  -F "height_cm=172" -F "weight_kg=65" -F "sex=f"
```

Response:

```json
{
  "measurements": {
    "bust_circumference": 92.3,
    "waist_circumference": 74.1,
    "hip_circumference": 99.8,
    "shoulder_width": 39.5,
    "arm_length": 55.2,
    "dress_length_shoulder_to_ankle": 131.7
  },
  "corrected": false,
  "size": {"recommended_size": "M", "driven_by": "hip"},
  "disclaimer": "Estimated from photos. Please review and adjust..."
}
```

`corrected: false` means the correction models aren't installed yet —
show a wider tolerance hint in the UI until they are.

### React upload snippet

```tsx
const form = new FormData();
form.append("front", frontFile);
form.append("side", sideFile);
form.append("height_cm", String(heightCm));

const res = await fetch(`${API_URL}/api/v1/measure`, { method: "POST", body: form });
if (!res.ok) {
  const { detail } = await res.json();
  // 422 detail is user-actionable: "front photo: body appears cut off..."
  setError(detail);
} else {
  const data = await res.json();
  setMeasurements(data.measurements); // render as EDITABLE fields
}
```

Design the result screen with editable inputs pre-filled from the API —
users correcting a value by 1–2 cm is normal and expected.

## Installing trained correction models

After running `train_correction.py` on your tailor dataset, copy the
`correction_*.joblib` files into `models/correction/` and restart (or add
a small admin endpoint that calls `correction.load()`). `/health` will
show `correction_models_loaded: true`.

## Error handling contract

- `415` wrong file type · `413` too large · `422` person not detected /
  body cut off / bad height (message is safe to show the user directly)
- `503` pose model unavailable (startup download failed — check network)

## Scaling path

1. **Now:** single VM, `uvicorn --workers 2`. MediaPipe inference is
   ~0.5 s/image on CPU — no GPU needed for this tier.
2. **More traffic:** more uvicorn workers (one pose model per process,
   the in-process lock stops mattering).
3. **SMPL upgrade (10–30 s/request):** move `_run_measurement` into a
   Celery task (same Redis/Celery pattern as EDCIP), have `/jobs` enqueue
   instead of using BackgroundTasks, keep `/jobs/{id}` identical. The
   route shapes were designed so the frontend never changes.

## Privacy notes (put this in your terms)

- Photos are processed in memory and not written to disk by default.
  If you later store them for model improvement, make it opt-in consent
  at upload time and store under anonymous IDs.
- Measurements are personal data — associate them with the user account
  over HTTPS only, and offer deletion.

## Docker

```bash
docker build -t body-measure-api .
docker run -p 8000:8000 body-measure-api
```
