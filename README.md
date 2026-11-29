# NidanFlow AI

**Ambient Vernacular Clinical Scribe & Patient-Care Assistant** — a responsive browser-based clinical documentation prototype supporting Kannada, Hindi, and code-mixed Indian English OPD consultations.

> **Prototype Disclaimer:** NidanFlow AI is a research and engineering prototype. It is not a certified medical device and is not intended for production clinical deployment without regulatory validation.

## Key Capabilities

- **Explicit Patient Consent & Browser Audio Conditioning:** Recording consent and separate caregiver-sharing consent bound to consultation IDs via server-issued consent tokens (`POST /api/consultations/consent`), paired with WebRTC noise suppression, echo cancellation, auto-gain control, and client-side VAD indicators.
- **Synchronous & Multi-Minute Batch Speech Recognition:** Short clips (`<= 30s`, `<= 10 MB`) route to Sarvam Saaras v4 synchronous REST (`model="saaras:v4"`, `mode="codemix"`). Multi-minute consultations (`> 30s` up to `600s` / 10 min, `<= 50 MB`) route asynchronously to Sarvam Saaras v4 Batch with neutral speaker labels (`Speaker 00`, `Speaker 01`, …) and segment-level timestamps. Temporary audio files and batch output directories are cleaned up after processing.
- **Clinician-Confirmed Speaker-Role Mapping & Provenance:** Clinicians explicitly map diarized speakers to `DOCTOR`, `PATIENT`, `CAREGIVER`, or `UNKNOWN` (never auto-assuming `Speaker 00` is the doctor). `GeminiClinicalExtractor` and `ClinicalValidationEngine` enforce strict role boundaries: only `DOCTOR`-attributed statements can populate active prescriptions, `PATIENT`/`CAREGIVER` medications are separated into historical/caregiver context, `UNKNOWN` statements are flagged for review, and vitals are separated by source (`doctor_measured`, `patient_reported`, `caregiver_reported`, `unknown_source`).
- **Voice-First Clinical Corrections:** Dedicated push-to-talk command capture (`<= 30s`) in Clinical Review interprets spoken edits into unapplied `PatchCommand` previews (Original vs. Proposed + provenance). Changes apply only after explicit clinician confirmation, re-run `ClinicalValidationEngine`, and automatically invalidate any prior approval.
- **Approval & Patient-Care Sharing Safeguards:** Server-side SHA-256 content-hash approval gating (`POST /api/consultations/approve`) covers the patient summary, prescription, and speaker-role mappings. `POST /api/synthesize` generates regional patient audio (`bulbul:v4-flash`) only for matching approved records. The frontend prepares a structured patient-care summary and invokes the browser Web Share API (or audio download, clipboard copy, and `wa.me` prefilled text handoff).

## Technology Stack

- **Frontend:** React 19, Vite 6, Tailwind CSS 4, Lucide React, Nginx (Docker)
- **Backend:** Python 3.13, FastAPI, Pydantic, Uvicorn, Sarvam AI SDK (`sarvamai`), Google Gen AI SDK (`google-genai`)
- **Containerization:** Docker, Docker Compose

## Prerequisites

- **Docker Desktop** (or Docker Engine + Docker Compose v2) — **no local Python or Node.js installation required** for containerized startup.
- *(Optional, for local non-Docker development)* Python 3.11+ and Node.js 20+.

## Docker Quick Start

1. Clone the repository and enter the project directory:

```bash
git clone https://github.com/Eshwar06-CY/NidanFlow.git
cd NidanFlow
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

4. Stop containers:

```bash
docker compose down
```

## Demo Mode

No `.env` file or API keys are required to start NidanFlow. When `SARVAM_API_KEY` and `GEMINI_API_KEY` are absent, the backend reports `operating_mode: "demo"`:

- Run simulated **Kannada Gastric**, **Hindi Fever**, and **Noisy OPD** scenarios without external API calls.
- Test explicit patient consent acceptance/decline, deterministic prescription validation/approval blocking, SHA-256 approval gating, browser speech synthesis fallback (where supported by the browser), and voice-command preview workflows.

## Optional Live Mode Configuration

To enable live Sarvam Saaras v4 STT/Batch diarization, Gemini clinical extraction, and Sarvam Bulbul v4 Flash TTS:

1. Copy `.env.example` to `.env`:

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
```

**macOS / Linux:**
```bash
cp .env.example .env
```

2. Set `SARVAM_API_KEY` and `GEMINI_API_KEY` in `.env` (never commit `.env`), then rebuild/restart:

```bash
docker compose up --build -d
```

## Local Development (Without Docker)

### 1. Backend

**Windows PowerShell:**
```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

**macOS / Linux:**
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

The Vite dev server runs on http://localhost:3000 and proxies `/api` requests to `http://localhost:8000`.

## Running Automated Tests

**Backend (49 deterministic unit and integration tests using mocked providers):**

```bash
cd backend
pytest tests -v
```

**Frontend production build:**

```bash
cd frontend
npm run build
```

## API Endpoints

| Method | Path | Description |
| ------ | ---- | ----------- |
| `GET` | `/api/health` | Service health check |
| `GET` | `/api/status` | Operating mode (`demo` / `live`), provider readiness, and duration limits |
| `POST` | `/api/speech/transcribe` | Standalone synchronous speech transcription (`<= 30s`) |
| `POST` | `/api/consultations/consent` | Record patient recording & caregiver-sharing consent |
| `POST` | `/api/process-consultation` | Combined `<= 30s` sync STT + clinical extraction + validation |
| `POST` | `/api/consultations/transcribe` | Sync (`<= 30s`) or async Batch (`> 30s..600s`) transcription |
| `GET` | `/api/consultations/transcribe/{job_id}` | Poll batch transcription job (consent & consultation isolated) |
| `POST` | `/api/consultations/speaker-mapping` | Save clinician-confirmed speaker-role mapping |
| `POST` | `/api/consultations/extract` | Speaker-aware clinical extraction & deterministic validation |
| `POST` | `/api/consultations/correction/transcribe` | Transcribe clinician push-to-talk correction (`<= 30s`) |
| `POST` | `/api/consultations/correction/interpret` | Interpret correction into unapplied `PatchCommand` preview |
| `POST` | `/api/consultations/correction/apply` | Apply clinician-confirmed patch, re-validate, and invalidate prior approval |
| `POST` | `/api/consultations/approve` | Record clinician approval bound to SHA-256 content & attribution hash |
| `POST` | `/api/synthesize` | Synthesize patient audio via Sarvam Bulbul v4 Flash for approved records |

## Known Limitations

- **In-Memory Backend State:** `consent_store`, `job_store`, `speaker_mapping_store`, `approval_store`, and `correction_audit_store` are in-memory and reset if the backend container restarts.
- **No User Authentication or Database Persistence:** Clinician identity authentication and persistent database storage are not implemented; consent tokens and `initiator_role` checks serve as workflow/safety guards.
- **No Raw Audio Persistence:** Consultation audio is processed in temporary server buffers and removed after processing; no raw audio archive is retained.
- **WhatsApp Sharing Handoff:** Sharing uses the browser Web Share API (when supported) or audio download, clipboard copy, and `wa.me` text handoff; direct WhatsApp Business API integration and delivery confirmation are not implemented.
- **Demo Mode vs. Live Mode:** Demo Mode uses simulated clinical scenarios and browser speech fallbacks without external AI calls; live transcription, diarization, Gemini extraction, and Sarvam Bulbul TTS require `SARVAM_API_KEY` and `GEMINI_API_KEY`.

## Troubleshooting

- **Port `3000` or `8000` already in use:** Stop conflicting local processes or update port mappings in `docker-compose.yml`.
- **Nginx `413` on large audio upload:** `frontend/nginx.conf` sets `client_max_body_size 55m` to match the 50 MB backend batch upload limit.
- **Containers unhealthy:** Run `docker compose logs backend` and `docker compose logs frontend` to inspect startup diagnostics.
