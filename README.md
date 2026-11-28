# NidanFlow AI

**Ambient Vernacular Clinical Scribe & Patient-Care Assistant** — a voice-first clinical documentation prototype supporting Kannada, Hindi, and code-mixed Indian English OPD consultations, built for the Scaler × Wispr Flow Hackathon.

> **Prototype Disclaimer:** NidanFlow AI is a hackathon research/engineering prototype. It is not a certified medical device and is not intended for production clinical deployment without regulatory validation.

## Key Capabilities

- **M4 — Explicit Patient Consent & Browser Audio Conditioning:** Recording consent (plus separate caregiver-sharing consent) bound to consultation IDs, with WebRTC noise suppression, echo cancellation, auto-gain control, and client-side VAD.
- **M5 — Multi-Minute Consultation Audio & Speaker Diarization:** Short clips (`<=30s`) route to Sarvam Saaras v3 REST; multi-minute consultations (`>30s` up to `600s` / 10 min) route asynchronously to Sarvam Saaras v4 Batch with neutral speaker labels (`Speaker 00`, `Speaker 01`) and segment timestamps.
- **M6 — Speaker-Aware Clinical Intelligence & Provenance:** Clinician-confirmed speaker-role mapping (`DOCTOR`, `PATIENT`, `CAREGIVER`, `UNKNOWN`), deterministic prescription safety (patient/caregiver-mentioned medications cannot become active prescriptions), and source-attributed vitals (`doctor_measured` vs `patient_reported`).
- **M7 — Voice-First Clinical Corrections:** Dedicated push-to-talk command capture in Review with structured `PatchCommand` previews (Original vs Proposed), explicit clinician confirmation, deterministic re-validation, and automatic approval invalidation.
- **Approval & Sharing Safeguards:** SHA-256 content-hash approval gating on `/api/consultations/approve` and `/api/synthesize`, regional Sarvam Bulbul v4 Flash patient audio playback, and structured WhatsApp patient-care package sharing.

## Technology Stack

- **Frontend:** React 19, Vite 6, Tailwind CSS 4, Lucide React, Nginx (Docker)
- **Backend:** Python 3.13, FastAPI, Pydantic, Uvicorn, Sarvam AI SDK (`sarvamai`), Google Gen AI SDK (`google-genai`)
- **Containerization:** Docker, Docker Compose

## Prerequisites

- **Docker Desktop** (or Docker Engine + Docker Compose v2) — **no local Python or Node.js installation required** for containerized startup.
- *(Optional, for local non-Docker development)* Python 3.11+ and Node.js 20+.

## Quick Start with Docker (Recommended)

### Demo Mode (No API Keys Required)

1. Clone the repository and enter the project directory:

```bash
git clone <YOUR_GITHUB_REPO_URL>
cd NidhanFlow
```

2. Build and start the containers:

```bash
docker compose up --build -d
```

3. Open the application:
   - **Frontend UI:** http://localhost:3000
   - **Backend API:** http://localhost:8000
   - **Backend Health Check:** http://localhost:8000/api/health
   - **Provider/Mode Status:** http://localhost:8000/api/status

Without API keys, NidanFlow starts in **Demo Mode**, allowing you to run **Kannada Gastric**, **Hindi Fever**, and **Noisy OPD** scenarios, test consent, test prescription validation/approval gating, and test voice-command interpretation previews.

4. Stop containers:

```bash
docker compose down
```

### Optional Live Mode Configuration (Sarvam AI + Gemini)

To enable live Sarvam speech recognition, speaker diarization, Gemini clinical extraction, and Sarvam Bulbul TTS:

1. Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

2. Fill in `SARVAM_API_KEY` and `GEMINI_API_KEY` in `.env` (never commit `.env`), then restart:

```bash
docker compose up --build -d
```

## Local Development (Without Docker)

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

## Running Automated Tests

```bash
cd backend
pytest tests -v
```

```bash
cd frontend
npm run build
```

## API Endpoints

| Method | Path | Description |
| ------ | ---- | ----------- |
| `GET` | `/api/health` | Service health check |
| `GET` | `/api/status` | Operating mode (`demo` / `live`), provider readiness, and duration limits |
| `POST` | `/api/consultations/consent` | Record patient recording & caregiver-sharing consent |
| `POST` | `/api/consultations/transcribe` | Sync (`<=30s`) or Batch (`>30s..600s`) speech transcription |
| `GET` | `/api/consultations/transcribe/{job_id}` | Poll asynchronous batch transcription job (consent & consultation isolated) |
| `POST` | `/api/consultations/speaker-mapping` | Save clinician-confirmed speaker-role mapping |
| `POST` | `/api/consultations/extract` | Speaker-aware clinical extraction & deterministic validation |
| `POST` | `/api/consultations/correction/transcribe` | Transcribe clinician push-to-talk correction (`<=30s`) |
| `POST` | `/api/consultations/correction/interpret` | Interpret correction into unapplied `PatchCommand` preview |
| `POST` | `/api/consultations/correction/apply` | Apply clinician-confirmed patch, re-validate, and invalidate prior approval |
| `POST` | `/api/consultations/approve` | Record clinician approval bound to SHA-256 content & attribution hash |
| `POST` | `/api/synthesize` | Synthesize patient audio for server-approved summaries only |

## Known Limitations

- **In-Memory State:** `consent_store`, `job_store`, `speaker_mapping_store`, `approval_store`, and `correction_audit_store` are in-memory and reset if the backend container restarts.
- **No Raw Audio Persistence:** Raw consultation audio is processed in temporary buffers and cleaned up immediately; no database or raw audio archive is retained.

## Troubleshooting

- **Port `3000` or `8000` already in use:** Stop conflicting local processes or update port mappings in `docker-compose.yml`.
- **Nginx `413` on large audio upload:** `frontend/nginx.conf` sets `client_max_body_size 55m` to match the 50 MB backend batch upload limit.
- **Containers unhealthy:** Run `docker compose logs backend` and `docker compose logs frontend` to inspect startup diagnostics.
