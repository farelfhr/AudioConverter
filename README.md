AudioConverter
==============

AudioConverter is a small FastAPI-based backend (with a simple SPA frontend) for converting
`.m4a` files to WAV (16‑bit PCM). It is designed as a building block for downstream
audio / Librosa projects, with room for future extensions such as queuing, auth, and
advanced loudness normalization.


### File tree (high level)

```text
.
├─ main.py                    # FastAPI app (API, SPA mount, batch endpoint)
├─ requirements.txt           # Python dependencies
├─ Dockerfile                 # Container build (installs ffmpeg)
├─ static/
│  └─ index.html              # Single-page UI for browser upload → preview → download
├─ scripts/
│  └─ convert_folder.py       # CLI to batch-convert a local folder of .m4a → WAV
├─ tests/
│  └─ test_api.py             # Basic pytest tests (health, invalid file)
└─ .github/
   └─ workflows/
      └─ ci.yml               # CI: lint, tests, Docker build
```


### Requirements

`requirements.txt` (runtime):

```text
fastapi==0.110.0
uvicorn[standard]==0.29.0
pydub==0.25.1
python-multipart==0.0.9
python-dotenv==1.0.1
```

Additional dev/CI tools (installed in CI workflow or manually as needed):

- **pytest**: for tests
- **flake8**: for linting


### FFMPEG / system dependencies

`pydub` relies on `ffmpeg` to perform the actual audio decoding/encoding.

- **Local (Linux/macOS)**: install ffmpeg via your package manager, for example:
  - Debian/Ubuntu: `sudo apt-get update && sudo apt-get install -y ffmpeg`
  - macOS (Homebrew): `brew install ffmpeg`
- **Windows**: install an ffmpeg build and ensure the `ffmpeg` binary is on your `PATH`.

The provided **Dockerfile** uses `python:3.10-slim` and installs ffmpeg directly:

```dockerfile
FROM python:3.10-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
```

This keeps everything in a single image while satisfying `pydub`'s needs.


Running locally
---------------

1. **Create and activate a virtualenv (optional but recommended)**:

```bash
cd AudioConverter
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate
```

2. **Install dependencies**:

```bash
pip install --upgrade pip
pip install -r requirements.txt
```

3. **Ensure ffmpeg is installed** (see section above).

4. **Run the FastAPI app with uvicorn**:

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

- API will be served at `http://localhost:8000`.
- SPA UI will be available at `http://localhost:8000/ui` (and `/` redirects to `/ui`).


Running via Docker
------------------

Build and run the container:

```bash
docker build -t audio-converter .
docker run --rm -p 8000:8000 audio-converter
```

The app will be accessible at `http://localhost:8000` (same endpoints as local run).


API contract
------------

**POST /api/convert**

- form fields:
  - `file` (required): audio `.m4a`
  - `sample_rate` (optional, int, default `44100`)
  - `channels` (optional, `"mono"|"stereo"`, default `"stereo"`)
  - `normalize` (optional, boolean, default `false`)
- response 200:

```json
{
  "id": "<uuid>",
  "download_url": "/api/download/{id}.wav",
  "original_filename": "audio.m4a",
  "sample_rate": 44100,
  "channels": "mono"
}
```

**GET /api/download/{id}**

- returns file stream with `Content-Type: audio/wav`

> Note: Internally the route is exposed as `/api/download/{id}.wav`, and the `download_url`
> returned by `/api/convert` matches this pattern (`/api/download/<uuid>.wav`).


Error format
------------

- All errors are normalized to JSON objects of the form:

```json
{ "error": "message" }
```

- FastAPI `HTTPException` and request validation errors are wrapped into this format with
  an appropriate HTTP status code (e.g. `400` for invalid input, `404` for missing
  conversion, `413` for too-large uploads, `500` for unexpected server errors).


Security & limits
-----------------

- **Upload size limit**: maximum file size is **50 MB** (enforced while streaming the
  upload to a temporary file).
- **Extension validation**: only files whose name ends in `.m4a` are accepted.
- **MIME validation**: `content_type` must be one of:
  - `audio/mp4`
  - `audio/m4a`
  - `audio/x-m4a`
  - `audio/aac`
- **Temporary files**: uploads are stored under `temp_uploads/` before conversion and
  converted outputs are stored under `converted_outputs/`. (A periodic cleanup job can
  be added later if needed.)


Example curl commands
---------------------

Basic single-file conversion:

```bash
curl -F "file=@sample.m4a" -F "sample_rate=16000" http://localhost:8000/api/convert -o response.json
```

Then, using the `id` from the JSON response:

```bash
curl -O http://localhost:8000/api/download/<id>
```

Batch conversion (Phase 4, for reference):

- Multiple files:

```bash
curl -X POST "http://localhost:8000/api/convert/batch" \
  -F "files=@a.m4a" \
  -F "files=@b.m4a" \
  -F "sample_rate=44100" \
  -F "channels=stereo" \
  -F "normalize=true" \
  -o converted_wavs.zip
```

- ZIP archive:

```bash
curl -X POST "http://localhost:8000/api/convert/batch" \
  -F "archive=@inputs.zip" \
  -F "sample_rate=44100" \
  -F "channels=mono" \
  -F "normalize=false" \
  -o converted_wavs.zip
```


CI, tests, and lint
-------------------

- **Tests**: basic pytest tests are in `tests/test_api.py`:
  - `/health` returns `{"status": "ok"}`.
  - invalid file upload to `/api/convert` returns a `400` with the error JSON format.
- **CI workflow**: `.github/workflows/ci.yml`:
  - installs runtime dependencies plus `pytest` and `flake8`,
  - runs `flake8` on `main.py`, `scripts`, and `tests`,
  - runs `pytest`,
  - builds the Docker image (`docker build . -t audio-converter:ci`).

You can run tests locally via:

```bash
pytest -q
```


Extension proposals (future work)
---------------------------------

- **Queueing / background jobs**:
  - Offload conversions to a task queue (e.g. RQ, Celery, or FastAPI background tasks)
    for better throughput and to support larger files.
- **Authentication & authorization**:
  - Protect the conversion endpoints with API keys, OAuth2, or JWT.
  - Rate-limit by user or API key to avoid abuse.
- **Advanced normalization / loudness**:
  - Implement EBU R128 loudness normalization (e.g. using `ffmpeg` loudnorm filter or
    a Python loudness library) instead of simple peak normalization.
  - Allow specifying target integrated LUFS and true-peak limits.
- **Cleanup & retention policies**:
  - Scheduled job to remove old entries from `converted_outputs/` and `temp_uploads/`.
  - Optional TTL per conversion ID, exposed in the API response.


Acceptance criteria & verification
---------------------------------

- **Backend minimal working (Phase 1 + 2)**:
  - `POST /api/convert` accepts `.m4a` and returns a JSON response matching the contract.
  - `GET /api/download/{id}` returns a WAV file with `Content-Type: audio/wav`.
  - Invalid files and requests return JSON errors in the `{ "error": "message" }` format.
- **Verification steps**:
  1. Start the app (`uvicorn main:app --reload` or run the Docker container).
  2. Use the curl examples above to upload `sample.m4a` and inspect the JSON response.
  3. Use the returned `id` to download the WAV and confirm it plays correctly.
  4. Run `pytest` to ensure the health and invalid-file tests pass.
  5. (Optional) Push to GitHub and confirm the CI workflow (`lint/tests/docker build`)
     completes successfully.
