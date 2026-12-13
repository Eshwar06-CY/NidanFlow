# WP-03C.3.2-R1 — Clinical Integrity & Concurrency Hardening Addendum

**Revision:** `0008_integrity_consent_expiry` (`down_revision = "0007_clinical_lifecycle"`)  
**Pre-0008 Backup:** `backups/nidanflow_pre_0008_20261212_145937.dump` (`148,549` bytes, `pg_restore --list` exit `0`)

## 1. Canonical Clinical Approval Hash (`compute_canonical_content_hash`)
- **Included fields:** `clinical_record_version_id`, `version_number`, `chief_complaint`, `symptom_duration`, `clinical_assessment`, `vitals` (doctor-measured `vitals_json`), `patient_reported_vitals` (`patient_reported_vitals_json`), `lifestyle_advice`, `precautions`, `follow_up`, `allergies`, `historical_medications`, `medical_history`, `caregiver_context`, `unassigned_clinical_flags`, `prescription_intent`, `no_medication_decision_evidence`, `no_medication_decision_provenance`, `detected_language`, `language_preference`, `speaker_mapping_confirmed`, `patient_summary` (`language`, `localized_text`, `english_text`), sorted `prescription` items (`medicine_name`, `dosage`, `frequency`, `duration`, `instructions`, `uncertain`, `source_type`, `validation_status`, `provenance_reference`), sorted active `speaker_mappings` (`speaker_id`, `assigned_role`, `confirmed`, `segment_overrides` sorted by `(segment_id, assigned_role)`), and sorted `clinical_provenance` rows.
- **Serialization:** Recursive normalization (`_normalize_canonical_value` for dicts, lists, `Decimal`, `UUID`, `Enum`, UTC `datetime`) -> `json.dumps(..., sort_keys=True, ensure_ascii=False)` -> `SHA-256`. Transient operational metadata (`created_at`, `created_by`, `audit_events`) is excluded.

## 2. Composite Transcript / Job / Consultation Integrity
- `transcription_jobs` enforces `uq_transcription_job_consultation_scope (clinic_id, consultation_id, id)`.
- `transcript_segments` enforces `fk_segment_job_scope (clinic_id, consultation_id, transcription_job_id) -> transcription_jobs(clinic_id, consultation_id, id) ON DELETE RESTRICT`.
- `TenantScopedRepository.persist_transcript_segments` additionally verifies `job.consultation_id == consultation_id` within `ctx.clinic_id`.

## 3. Consent Token Expiry & Binding
- `consent_events.expires_at` (`TIMESTAMPTZ NULL`) stores `captured_at + CONSENT_TOKEN_TTL_SECONDS` (default `3600s`, bounded `[60, 86400]`) for new `GRANTED` rows without mutating historical append-only rows.
- `verify_recording_consent` enforces `decision == 'GRANTED'`, `expires_at IS NOT NULL`, `expires_at > now` (UTC), `patient_id` match (when provided), `purpose` match, and constant-time SHA-256 `consent_token_hash` verification.

## 4. Multi-Connection PostgreSQL Concurrency Verification
- Tested on disposable `nidanflow_test` as `nidanflow_app` using `ThreadPoolExecutor` + `threading.Barrier(2)`:
  - **Scenario A:** Concurrent `approve_clinical_record_version` vs `apply_correction_create_version`.
  - **Scenario B:** Two simultaneous `approve_clinical_record_version` calls.
  - **Scenario C:** Concurrent `save_speaker_mappings` vs `approve_clinical_record_version`.
- Verified `<= 1` active `APPROVED` row and hash consistency with the final persisted version/mapping state.
