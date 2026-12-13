# WP-03C.3.2 — Schema Migration 0007 & Persistent Clinical Repositories

**Revision:** `0007_clinical_lifecycle` (`down_revision = "0006_security_least_privilege"`)  
**Scope:** Additive schema migration + `TenantScopedRepository` clinical lifecycle persistence (Release 1 route cutover remains deferred to `WP-03C.3.3`).

## 1. Migration 0007 Schema Changes
- `consent_events`: Added `consent_token_hash VARCHAR(64)` + index `ix_consent_events_token_hash` (`clinic_id, consultation_id, consent_token_hash`). Stores SHA-256 hex digest of server-issued opaque consent tokens; never raw tokens.
- `transcription_jobs`: Added `language_preference VARCHAR(16)`, `duration_seconds DOUBLE PRECISION`, `error_message TEXT`, `uq_transcription_job_scope_id`, and `ix_transcription_jobs_clinic_consultation`.
- `transcript_segments`: Added `transcription_job_id UUID` + composite FK `fk_segment_job_scope` (`clinic_id, transcription_job_id -> transcription_jobs.clinic_id, id`).
- `speaker_mappings`: Added `segment_overrides_json JSON NOT NULL DEFAULT '[]'` to persist `SegmentRoleOverride` entries.
- `clinical_record_versions`: Added `detected_language`, `language_preference`, `speaker_mapping_confirmed`, and `patient_reported_vitals_json JSON NOT NULL DEFAULT '{}'` (strictly separate from doctor-measured `vitals_json`).
- `prescription_items`: Added `uncertain BOOLEAN NOT NULL DEFAULT true`, `source_type VARCHAR(32) NOT NULL DEFAULT 'AI_EXTRACTED'`, and `ck_prescription_source_type` (`AI_EXTRACTED`, `CLINICIAN_ENTERED`, `CLINICIAN_EDITED`).
- `consultation_artifacts`: Added `clinical_record_version_id UUID` (`fk_artifact_version_scope`) and `language_code VARCHAR(16)`.
- `communication_records`: Added `language_code VARCHAR(16)`.
- **Downgrade policy:** `downgrade()` raises `RuntimeError` to prevent silent destruction of persisted clinical/consent data; recovery uses a verified pre-0007 backup.

## 2. Canonical Clinical Content Hash
`TenantScopedRepository.compute_canonical_content_hash` computes a deterministic `SHA-256` over sorted JSON (`sort_keys=True, ensure_ascii=False`) loaded exclusively from persisted DB rows:
- `clinical_record_version_id`, `version_number`, `chief_complaint`, `symptom_duration`, `clinical_assessment`, `vitals` (doctor-measured `vitals_json`), `prescription_intent`, `patient_summary` (`language`, `localized_text`, `english_text`), sorted `prescription` items (`medicine_name`, `dosage`, `frequency`, `duration`, `source_type`), and sorted active `speaker_mappings` (`speaker_id`, `assigned_role`, `segment_overrides`).
- `approve_clinical_record_version` always computes and stores this server-side hash (never trusting client-supplied hashes).

## 3. Repository Transaction Boundaries & RLS/Grants
- All 12+ new `TenantScopedRepository` methods require a verified `TenantContext`, filter by `ctx.clinic_id`, and rely on `0005`/`0006` `FORCE ROW LEVEL SECURITY` under `nidanflow_app`.
- `save_speaker_mappings`, `create_clinical_record_version`, `apply_correction_create_version`, and `approve_clinical_record_version` lock the `Consultation` row `FOR UPDATE` on PostgreSQL and invalidate active approvals atomically when mappings or records change.
- External AI provider calls (Sarvam/Gemini) must execute outside database transactions.

## 4. Test Database Isolation
- `test_pg_rls_security_foundation.py` and `test_pg_clinical_lifecycle_repositories.py` require `TEST_PG_DATABASE_URL`, never fall back to `DATABASE_URL`, and reject the live `nidanflow` database.
