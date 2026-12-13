# NidanFlow — WP-03C.3.1: Persistent Clinical Lifecycle Architecture & Readiness Audit

**Project:** `D:\NidhanFlow`  
**Mode:** Strictly read-only architecture and readiness audit (no code, schema, or database changes)  
**Security Baseline:** WP-03C.2 Stage 2-R2 (`0006_security_least_privilege`)

---

## 1. Executive Summary

NidanFlow's PostgreSQL security foundation (`0001`–`0006`, `nidanflow_app`, `FORCE ROW LEVEL SECURITY`, `SECURITY DEFINER` RPCs, and `TenantScopedRepository`) is in place, **but the active Release 1 clinical engine remains 100% in-memory and unauthenticated**. Every clinical workflow step from consent capture to TTS synthesis currently bypasses `get_authenticated_identity`, `get_tenant_context`, and PostgreSQL persistence.

Readiness assessment highlights:
- **P0 — Unauthenticated & Client-Trusted Clinical Endpoints:** All 11 Release 1 clinical/speech/synthesis routes lack authentication and trust client-supplied `consultation_id`, `initiator_role`, and `doctor_confirmed`.
- **P0 — Volatile In-Memory Clinical State:** All 5 clinical/job stores (`consent_store`, `job_store`, `speaker_mapping_store`, `approval_store`, `correction_audit_store`) vanish on process restart and fail under multi-worker deployments.
- **P0 — Schema/Repository Gaps Blocking Direct Cutover:** `speaker_mappings` cannot persist per-segment role overrides (`SegmentRoleOverride`); `clinical_record_versions` lacks explicit fields for `speaker_mapping_confirmed` and separate patient-reported vs. doctor-measured vitals provenance; `TenantScopedRepository.approve_clinical_record_version` trusts client-supplied `content_hash` rather than recomputing the canonical SHA-256 hash server-side.
- **Demo Mode Preservation Requirement:** Release 1 Demo Mode (no API keys / unauthenticated public demo) must remain explicitly isolated from authenticated, PostgreSQL-persisted clinic workflows.

---

## 2. Existing Release 1 Architecture & Lifecycle

Tracing the active end-to-end flow across [consultationService.js](file:///d:/NidhanFlow/frontend/src/services/consultationService.js), [consultation.py](file:///d:/NidhanFlow/backend/routes/consultation.py), [speech.py](file:///d:/NidhanFlow/backend/routes/speech.py), and [synthesis.py](file:///d:/NidhanFlow/backend/routes/synthesis.py):

1. **Consultation Start (Frontend-only):** Client generates a string `consultation_id`; no backend `consultations` or `clinic_patients` row is created.
2. **Consent Capture (`POST /api/consultations/consent`):** [record_consultation_consent](file:///d:/NidhanFlow/backend/routes/consultation.py#L49-L65) writes `ConsentRecord` (with ephemeral `consent_token`) to `consent_store` ([consent_store.py](file:///d:/NidhanFlow/backend/services/clinical/consent_store.py#L25-L44)).
3. **Audio Upload & Transcription (`POST /api/consultations/transcribe`, `GET /api/consultations/transcribe/{job_id}`, `POST /api/speech/transcribe`):** Validates `consent_store`, reads bounded audio (`read_bounded_upload`), routes `<=30s` to `SarvamSTTProvider` and `>30s..<=600s` to `SarvamBatchSTTProvider`, and stores job + `SpeechTranscriptionResponse` in `job_store` ([job_store.py](file:///d:/NidhanFlow/backend/services/speech/job_store.py#L24-L64)).
4. **Speaker Mapping (`POST /api/consultations/speaker-mapping`):** [save_speaker_role_mapping](file:///d:/NidhanFlow/backend/routes/consultation.py#L203-L229) validates `consent_store`, derives `role_attributed_segments` (including `segment_overrides`), saves to `speaker_mapping_store` ([speaker_mapping.py](file:///d:/NidhanFlow/backend/services/clinical/speaker_mapping.py#L120-L147)), and invalidates `approval_store`.
5. **Clinical Extraction (`POST /api/consultations/extract` or `POST /api/process-consultation`):** Runs `GeminiClinicalExtractor` + `ClinicalValidationEngine.validate(...)`, builds `ConsultationProcessResponse`, and returns it in HTTP JSON only (not persisted).
6. **Voice/Manual Corrections (`POST /api/consultations/correction/{transcribe,interpret,apply}`):** [apply_voice_correction_command](file:///d:/NidhanFlow/backend/routes/consultation.py#L448-L467) checks `payload.initiator_role == "DOCTOR"`, mutates the JSON `clinical_note` in memory via `VoiceCorrectionApplier.apply` ([voice_correction.py](file:///d:/NidhanFlow/backend/services/clinical/voice_correction.py#L507-L647)), invalidates `approval_store`, and appends to `correction_audit_store`.
7. **Clinician Approval (`POST /api/consultations/approve`):** [approve_consultation](file:///d:/NidhanFlow/backend/routes/consultation.py#L307-L384) checks `doctor_confirmed`, non-placeholder summaries, unresolved `UNKNOWN` flags/speakers, and `ClinicalValidationEngine.validate`, then stores SHA-256 `content_hash` in `approval_store` ([approval_store.py](file:///d:/NidhanFlow/backend/services/clinical/approval_store.py#L56-L72)).
8. **Patient Audio & WhatsApp Handoff (`POST /api/synthesize`):** [synthesize_patient_audio](file:///d:/NidhanFlow/backend/routes/synthesis.py#L11-L52) verifies `approval_store` hash and exact summary text match, calls `SarvamTTSProvider`, and returns base64 audio; frontend [patientCareSharing.js](file:///d:/NidhanFlow/frontend/src/services/patientCareSharing.js) formats the WhatsApp message client-side.

---

## 3. Endpoint-by-Endpoint Security Assessment

| Endpoint | Current Auth | Client-Trusted Fields | Required Auth & Role | RLS & Tenant Isolation Status | Severity |
|---|---|---|---|---|---|
| `POST /api/consultations/consent` | None | `consultation_id` | `get_tenant_context` (`DOCTOR`, `CLINICAL_STAFF`, `RECEPTIONIST`) | **Unprotected**; can overwrite any `consultation_id` consent | **P0** |
| `POST /api/consultations/transcribe` | `consent_token` only | `consultation_id` | `get_tenant_context` (`DOCTOR`, `CLINICAL_STAFF`) | **Unprotected**; no clinic/patient ownership | **P0** |
| `GET /api/consultations/transcribe/{job_id}` | `consent_token` only | `consultation_id` | `get_tenant_context` (`DOCTOR`, `CLINICAL_STAFF`) | **Unprotected**; job scoped only by string `consultation_id` | **P0** |
| `POST /api/speech/transcribe` | `consent_confirmed=true` or token | `consent_confirmed`, `consultation_id` | `get_tenant_context` (clinic) or explicit Demo boundary | **Unprotected**; `consent_confirmed=true` is self-asserted | **P1** |
| `POST /api/consultations/speaker-mapping` | `consent_token` only | `consultation_id` | `get_tenant_context` (`DOCTOR` or `CLINICAL_STAFF` per RBAC) | **Unprotected**; mutates `speaker_mapping_store` & invalidates `approval_store` | **P0** |
| `POST /api/consultations/extract` | `consent_token` only | `consultation_id`, `role_attributed_segments` | `get_tenant_context` (`DOCTOR`, `CLINICAL_STAFF`) | **Unprotected**; client can pass unverified `role_attributed_segments` | **P0** |
| `POST /api/process-consultation` | `consent_token` only | `consultation_id` | `get_tenant_context` (`DOCTOR`, `CLINICAL_STAFF`) | **Unprotected**; sync STT+Gemini without tenant context | **P0** |
| `POST /api/consultations/approve` | None | `consultation_id`, `doctor_confirmed` | `get_tenant_context` + `require_doctor_approver` (`DOCTOR` + `CLINICAL_APPROVE`) | **Unprotected**; any caller can set `doctor_confirmed=true` | **P0** |
| `POST /api/consultations/correction/transcribe` | None | `initiator_role="DOCTOR"` | `get_tenant_context` (`DOCTOR` + `CLINICAL_EDIT`) | **Unprotected**; trusts `Form("DOCTOR")` | **P0** |
| `POST /api/consultations/correction/interpret` | None | `initiator_role="DOCTOR"` | `get_tenant_context` (`DOCTOR` + `CLINICAL_EDIT`) | **Unprotected**; trusts `payload.initiator_role` | **P0** |
| `POST /api/consultations/correction/apply` | None | `initiator_role="DOCTOR"`, `clinician_confirmed` | `get_tenant_context` (`DOCTOR` + `CLINICAL_EDIT`) | **Unprotected**; trusts `initiator_role` & `clinician_confirmed` | **P0** |
| `POST /api/synthesize` | `approval_store` hash check | `consultation_id` | `get_tenant_context` (`DOCTOR`, `CLINICAL_STAFF`) | **Unprotected**; relies on volatile in-memory `approval_store` | **P0** |
| `/api/v2/clinics/current/*` | JWT + `X-Clinic-Id` | `content_hash` on `/approve` | Enforced via `get_tenant_context` + `require_doctor_approver` | RLS active (`nidanflow_app`); **P1:** `/approve` trusts client `content_hash` | **P1** |

---

## 4. Current In-Memory State Inventory

| Store | Location | Restart & Multi-Worker Impact | Severity |
|---|---|---|---|
| `consent_store` (`ConsultationConsentStore`) | [consent_store.py](file:///d:/NidhanFlow/backend/services/clinical/consent_store.py#L19-L73) | All consent tokens lost on restart; subsequent `/transcribe`, `/extract`, `/speaker-mapping` fail with `403`. | **P0** |
| `job_store` (`TranscriptionJobStore`) | [job_store.py](file:///d:/NidhanFlow/backend/services/speech/job_store.py#L24-L64) | In-flight batch STT `sarvam_job_id` & completed results lost; polling returns `404`. | **P0** |
| `speaker_mapping_store` (`SpeakerMappingStore`) | [speaker_mapping.py](file:///d:/NidhanFlow/backend/services/clinical/speaker_mapping.py#L23-L147) | Confirmed speaker-to-role maps and `segment_overrides` lost; `/extract` & `/approve` lose attribution. | **P0** |
| `approval_store` (`ConsultationApprovalStore`) | [approval_store.py](file:///d:/NidhanFlow/backend/services/clinical/approval_store.py#L15-L103) | Server-side SHA-256 approvals lost; `/api/synthesize` returns `403`. | **P0** |
| `correction_audit_store` (`CorrectionAuditStore`) | [voice_correction.py](file:///d:/NidhanFlow/backend/services/clinical/voice_correction.py#L484-L500) | Complete loss of clinician edit/correction audit history. | **P1** |

---

## 5. Database Persistence Mapping

| Current State / Store | Existing Database Model (`models.py`) | Missing Requirements | Proposed Migration (`0007`) |
|---|---|---|---|
| Implicit string `consultation_id` | `Consultation`, `Patient`, `ClinicPatient` | Create/resolve `consultations` row + `create_or_link_clinic_patient` for clinic-scoped consultations | No DDL needed (optional `external_reference` unique per clinic if preserving string IDs) |
| `consent_store` | `ConsentEvent` (append-only) | Store SHA-256 `consent_token_hash` (or bind consent check to `clinic_id` + `consultation_id` + `ConsentEvent` latest `GRANTED` decision) | Optional `consent_token_hash` column on `consent_events` |
| `job_store` | `TranscriptionJob`, `TranscriptSegment` | Persist `language_preference`, `duration_seconds`, `error_message` on `TranscriptionJob`; persist `TranscriptSegment` rows on sync/batch completion | Add `language_preference`, `duration_seconds`, `error_message` to `transcription_jobs` |
| `speaker_mapping_store` | `SpeakerMapping` | Persist `segment_overrides` (`SegmentRoleOverride`) alongside speaker-level mappings | Add `segment_overrides_json` (`JSONB`/`JSON`) to `speaker_mappings` (or `assigned_role` on `transcript_segments`) |
| Extraction / SOAP / Summary | `ClinicalRecordVersion`, `PrescriptionItem`, `ClinicalProvenance` | Persist `detected_language`, `language_preference`, `speaker_mapping_confirmed`, separate patient-reported vitals, and `PrescriptionItem.source_type` / `uncertain` | Add columns to `clinical_record_versions` & `prescription_items` |
| `approval_store` | `ClinicalApproval` | Compute canonical SHA-256 `content_hash` server-side from persisted `ClinicalRecordVersion` + `PrescriptionItem` + `SpeakerMapping`; invalidate on mapping/correction | None (schema already supports `content_hash`, `invalidated_at`, `uq_one_active_approval_per_consultation`) |
| `correction_audit_store` | `ClinicalCorrectionEvent` | Persist `PROPOSED` / `APPLIED` / `REJECTED` / `AMBIGUOUS` events and create new `ClinicalRecordVersion` on apply | None (all lifecycle columns exist from `0003`) |
| Audio & TTS / WhatsApp | `ConsultationArtifact`, `CommunicationRecord` | Record TTS synthesis and WhatsApp handoff events linked to `clinical_record_version_id` & `consent_event_id` | None (schema exists) |

---

## 6. Existing Model Gaps (`models.py`)

1. **`SpeakerMapping` (`models.py:256-275`) — P0:** Models only `(consultation_id, speaker_id, assigned_role, mapping_version)`. Cannot persist `segment_overrides` (`SegmentRoleOverride`), which WP-LIVE-02 relies on when a single diarized speaker contains both Doctor and Patient speech.
2. **`TranscriptionJob` (`models.py:215-231`) — P1:** Missing `language_preference`, `duration_seconds`, and `error_message` needed by `TranscriptionJobStatusResponse` (`poll_job_once`).
3. **`ClinicalRecordVersion` (`models.py:278-313`) — P1:** Missing `detected_language`, `language_preference`, `speaker_mapping_confirmed`, and structured separation for `patient_reported_vitals` vs. doctor-measured `vitals_json` (currently `vitals_json` is a single dict).
4. **`PrescriptionItem` (`models.py:316-335`) — P1:** Missing `uncertain` boolean and `source_type` (`AI_EXTRACTED`, `CLINICIAN_ENTERED`, `CLINICIAN_EDITED`) required by Final Patient Communication Polish.
5. **`ConsentEvent` (`models.py:170-191`) — P1:** Missing `consent_token_hash` if bearerless/stateless token checks are retained alongside `TenantContext`, plus `caregiver_sharing_consented` is currently modeled as a separate `consent_type` row rather than a single combined object.

---

## 7. Authentication & Authorization Requirements

- **Clinic-Scoped Endpoints (`/api/v2/clinics/current/...` or authenticated `/api/consultations/...`):**
  - Require `ctx: TenantContext = Depends(get_tenant_context)` (JWT + `UserSession` + active `ClinicMembership` via `X-Clinic-Id`).
  - **RBAC Mapping:**
    - `CLINICAL_WRITE` (`DOCTOR`, `CLINICAL_STAFF`): consultation creation, consent capture, transcription upload/poll, speaker mapping, extraction.
    - `CLINICAL_APPROVE` (`DOCTOR` only via `require_doctor_approver(ctx)`): clinical approval.
    - `CLINICAL_EDIT` (`DOCTOR` only): voice/manual corrections.
    - `CLINICAL_READ` (`DOCTOR`, `CLINICAL_STAFF`, `CLINIC_ADMIN`, `READ_ONLY_AUDITOR`): reading consultations, versions, provenance, and TTS synthesis of approved summaries.
- **Demo Mode Boundary (`P1`):**
  - Unauthenticated public Demo Mode (Kannada Gastric / pre-built scenarios) must remain client-side or behind an explicit `/api/demo/*` boundary that **never** touches PostgreSQL clinic tables or `nidanflow_app` RLS.

---

## 8. Tenant-Isolation Requirements

- Every repository write/read must pass `ctx: TenantContext` (`ctx.clinic_id`, `ctx.user_id`), relying on `set_rls_tenant_context(session, ctx.clinic_id)` (`0005` `FORCE ROW LEVEL SECURITY`) + explicit `clinic_id == ctx.clinic_id` filters.
- Patient creation/linking must use `public.create_or_link_clinic_patient(...)` (`0006`).
- Consultation lookup must verify `Consultation.clinic_id == ctx.clinic_id` (returning `404` on cross-clinic IDs, as `TenantScopedRepository.get_consultation` already does).
- Audit events for consent, extraction, speaker mapping, approval, correction, and communication must be written in the **same database transaction** as the clinical mutation (`AuditEvent(clinic_id=ctx.clinic_id, ...)`).

---

## 9. Clinical Safety Preservation Matrix

| Frozen Release 1 Safety Control | Current Implementation | Persistent Cutover Requirement |
|---|---|---|
| Explicit clinician speaker mapping & `segment_overrides` | `speaker_mapping_store` | Persist speaker mappings + `segment_overrides` in `speaker_mappings`; invalidate `ClinicalApproval` on any mapping change. |
| Patient-reported vs. doctor-measured vitals | `ConsultationProcessResponse` + `validator.py` | Persist `patient_reported_vitals` separately from doctor-measured `vitals_json`; never auto-promote. |
| `PrescriptionIntent` 3-state & `UNKNOWN` speaker block | `ClinicalRecordVersion` `ck_prescription_intent` + `validator.py` | Preserve `NOT_YET_DOCUMENTED` / `NO_MEDICATION_PRESCRIBED` / `PRESCRIBED` and `no_medication_decision_provenance`. |
| Content-hash approval & TTS gating | `approval_store.compute_content_hash` + `synthesis.py` | Recompute canonical SHA-256 server-side from persisted DB rows; reject `/synthesize` unless active `ClinicalApproval.content_hash` matches. |
| Explicit clinician confirmation for corrections | `VoiceCorrectionApplier.apply` | Require `DOCTOR` `TenantContext`, persist `ClinicalCorrectionEvent`, create new `ClinicalRecordVersion`, invalidate `ClinicalApproval`. |
| Kannada/Hindi/English summary & WhatsApp handoff | `patient_summary_json` + `patientCareSharing.js` | Preserve localized + English reference summaries; record `CommunicationRecord` on TTS/WhatsApp handoff. |

---

## 10. Reliability & Recovery Assessment

- **Restart & Multi-Worker Recovery (`P0`):** Persisting `ConsentEvent`, `TranscriptionJob`, `TranscriptSegment`, `SpeakerMapping`, `ClinicalRecordVersion`, `ClinicalApproval`, and `ClinicalCorrectionEvent` to PostgreSQL eliminates single-process affinity and restart data loss.
- **Concurrent Approval / Correction (`P1`):** `uq_one_active_approval_per_consultation` (`models.py:392-397`) prevents two concurrent `APPROVED` rows; `TenantScopedRepository.approve_clinical_record_version` should lock the `Consultation` row `FOR UPDATE` before invalidating/inserting.
- **Batch STT Recovery (`P1`):** Persisting `sarvam_job_id` in `transcription_jobs` allows any worker to resume polling `SarvamBatchSTTProvider.poll_job_once` after a restart, writing `TranscriptSegment` rows atomically on `completed`.
- **Audio Artifact Retention (`P2`):** Raw audio bytes remain transient in `/tmp` during STT processing and are deleted in `finally`; `ConsultationArtifact` can record checksum/duration/size metadata without storing raw PHI audio on disk unless object storage is added later.
- **Provider Retries (`P2`):** Keep Sarvam/Gemini timeouts (`PROVIDER_TIMEOUT_SECONDS`) outside open DB transactions so slow external HTTP calls do not hold PostgreSQL locks or pooled connections idle-in-transaction.

---

## 11. Proposed Implementation Work Packages

1. **WP-03C.3.2 — Schema Migration `0007` & Persistent Clinical Repositories:**
   - Add Migration `0007_clinical_lifecycle_columns` (`speaker_mappings.segment_overrides_json`, `transcription_jobs` metadata columns, `clinical_record_versions` language/vitals separation columns, `prescription_items` `source_type`/`uncertain`, `consent_events.consent_token_hash`).
   - Extend `TenantScopedRepository` with transactional methods for patient/consultation provisioning, consent, transcription jobs/segments, speaker mappings, clinical record versions, server-hashed approvals, corrections, and communication records.
2. **WP-03C.3.3 — Authenticated Clinical API Cutover & Frontend Integration:**
   - Wire authenticated `/api/v2/clinics/current/...` clinical lifecycle endpoints (or migrate Release 1 endpoints behind `TenantContext` while keeping Demo Mode explicitly separated).
   - Replace client-supplied `initiator_role`, `doctor_confirmed`, and `content_hash` trust with server-derived `TenantContext` and canonical DB hashing.
   - Update frontend `consultationService.js` to pass `Authorization` + `X-Clinic-Id` and support consultation reload/recovery.
3. **WP-03C.3.4 — Restart Durability, Concurrency & Clinical Safety Regression Verification:**
   - Verify all 14+ clinical safety rules, multi-worker/restart survival, cross-clinic RLS isolation on disposable `nidanflow_test`, and Demo Mode preservation.

---

## 12. Migration Dependencies & Risks

- **Depends on:** `0006_security_least_privilege` (`nidanflow_owner`, `nidanflow_migrator`, `nidanflow_app`, `FORCE RLS`).
- **Append-Only Constraint Risk (`P1`):** `consent_events` and `audit_events` are append-only (`0005`). Any schema change to `consent_events` in `0007` must be additive (`ADD COLUMN ... NULL`) and never `UPDATE` existing rows.
- **Long-Lived DB Transaction Risk (`P1`):** Sarvam STT and Gemini extraction take 2–45s; **never** hold a PostgreSQL transaction open across external AI provider calls. Pattern: short TX1 (verify consent/consultation) -> external provider HTTP call -> short TX2 (persist results + audit).

---

## 13. Test Strategy & Acceptance Criteria

- **PostgreSQL Persistence & RLS Tests (`TEST_PG_DATABASE_URL` -> disposable DB as `nidanflow_app`):**
  - Full lifecycle persistence across simulated process restart (clear SQLAlchemy session/app state, reload consultation, verify consent, segments, speaker mappings + overrides, record version, approval hash, and TTS synthesis succeed).
  - Cross-clinic `404` / RLS denial on every clinical endpoint.
  - Non-`DOCTOR` (`CLINICAL_STAFF`, `RECEPTIONIST`) `403` on approval and clinical corrections.
  - Concurrent approval & correction race tests (`FOR UPDATE` + `uq_one_active_approval_per_consultation`).
- **Clinical Safety Regression:** All existing clinical safety tests (`test_wp02_*`, `test_wp_live_02_*`, `test_wp_live_04_*`, `test_wp_live_05_*`, `test_prescription_intent.py`, `test_patient_only_consultation.py`, `test_unknown_speaker_safety.py`, frontend `36` tests) must pass unchanged.

---

## 14. Explicit Blockers & Unresolved Design Decisions

1. **Cutover Strategy Decision (P0):** Should existing `/api/consultations/*` routes be converted in-place to require `TenantContext` (breaking unauthenticated callers unless Demo Mode is strictly frontend-only / `/api/demo/*`), or should the full lifecycle live under `/api/v2/clinics/current/consultations/*` with `/api/consultations/*` deprecated?
2. **Patient Creation UX in Consultation Workspace (P1):** When a doctor starts a live consultation in `/workspace`, how is the patient selected/created (`create_or_link_clinic_patient` requires `patient_reference`, `full_name`, `clinic_patient_number`)? A minimal clinic patient selector or auto-generated provisional patient record decision is needed before WP-03C.3.2.
3. **Consent Token vs. Authenticated Session (P1):** Once all clinical endpoints require JWT + `X-Clinic-Id` + DB `ConsentEvent` lookup (`decision = 'GRANTED'`), decide whether `consent_token` is still needed for API compatibility or kept as a hashed `consent_token_hash` defense-in-depth check.

---

**AUDIT COMPLETE — STOP AND AWAIT REVIEW BEFORE WP-03C.3.2 AUTHORIZATION**
