/**
 * Authenticated, tenant-scoped V2 clinical API client (`/api/v2/clinics/current/*`).
 *
 * Uses `authenticatedFetch` (in-memory Bearer token, `X-Clinic-Id`, `credentials: 'include'`,
 * single refresh retry on 401). Never falls back to unauthenticated legacy R1 endpoints.
 */
import { authenticatedFetch } from './authService.js';

export const V2_CLINICAL_BASE = '/api/v2/clinics/current';

async function parseErrorOrJson(response, fallbackMessage) {
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail =
      typeof data?.detail === 'string'
        ? data.detail
        : data?.detail?.message || `${fallbackMessage} (HTTP ${response.status})`;
    const err = new Error(detail);
    err.status = response.status;
    throw err;
  }
  return data;
}

export async function searchClinicPatients({
  clinicId,
  query = '',
  limit = 25,
  offset = 0,
  fetchImpl = authenticatedFetch,
}) {
  const params = new URLSearchParams({
    q: query,
    limit: String(limit),
    offset: String(offset),
  });
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/patients?${params.toString()}`,
    { method: 'GET' },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to search clinic patients');
}

/**
 * Register a walk-in patient in the active clinic.
 * Initial registration collects full_name (required), preferred_language (required),
 * and phone (optional). No DOB or sex fields are sent.
 */
export async function registerClinicPatient({
  clinicId,
  fullName,
  preferredLanguage,
  phone = '',
  fetchImpl = authenticatedFetch,
}) {
  const payload = {
    full_name: fullName.trim(),
    preferred_language: preferredLanguage.trim(),
  };
  if (phone && phone.trim()) {
    payload.phone = phone.trim();
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/patients`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to register patient');
}

export async function createTenantConsultation({
  clinicId,
  patientId,
  consultationType = 'OPD',
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations`,
    {
      method: 'POST',
      body: JSON.stringify({
        patient_id: patientId,
        consultation_type: consultationType,
      }),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to create consultation');
}

export async function getTenantConsultationBundle({
  clinicId,
  consultationId,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}`,
    { method: 'GET' },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to load consultation');
}

export async function recordTenantConsent({
  clinicId,
  consultationId,
  decision = 'GRANTED',
  consentType = 'RECORDING',
  consentVersion = '1.0.0',
  purpose = 'ambient_clinical_recording',
  captureMethod = 'UI_MODAL',
  ttlSeconds,
  fetchImpl = authenticatedFetch,
}) {
  const payload = {
    consent_type: consentType,
    decision,
    consent_version: consentVersion,
    purpose,
    capture_method: captureMethod,
  };
  if (typeof ttlSeconds === 'number') {
    payload.ttl_seconds = ttlSeconds;
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/consent`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to record patient consent');
}

export async function submitTenantTranscription({
  clinicId,
  consultationId,
  consentToken,
  audioBlob,
  filename = 'consultation.webm',
  mimeType = '',
  language = 'auto',
  durationSeconds,
  fetchImpl = authenticatedFetch,
}) {
  const formData = new FormData();
  const safeBlob = mimeType && audioBlob.type !== mimeType
    ? new Blob([audioBlob], { type: mimeType })
    : audioBlob;
  formData.append('file', safeBlob, filename);
  formData.append('consent_token', consentToken);
  formData.append('language', language || 'auto');
  if (typeof durationSeconds === 'number' && Number.isFinite(durationSeconds)) {
    formData.append('duration_seconds', String(durationSeconds));
  }

  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/transcribe`,
    {
      method: 'POST',
      body: formData,
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to submit transcription');
}

/**
 * Retrieve transcription job status/segments.
 * Sends the consent token strictly in the `X-Consent-Token` header (never in query string).
 */
export async function getTenantTranscriptionStatus({
  clinicId,
  consultationId,
  jobId,
  consentToken,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/transcribe/${encodeURIComponent(jobId)}`,
    {
      method: 'GET',
      headers: {
        'X-Consent-Token': consentToken,
      },
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to retrieve transcription status');
}

export async function saveTenantSpeakerMapping({
  clinicId,
  consultationId,
  consentToken,
  mappings,
  segmentOverrides = [],
  clinicianConfirmed = false,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/speaker-mapping`,
    {
      method: 'POST',
      body: JSON.stringify({
        consent_token: consentToken,
        mappings,
        segment_overrides: segmentOverrides,
        clinician_confirmed: Boolean(clinicianConfirmed),
      }),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to save speaker mapping');
}

export async function extractTenantClinicalRecord({
  clinicId,
  consultationId,
  consentToken,
  languagePreference = 'auto',
  detectedLanguage,
  fetchImpl = authenticatedFetch,
}) {
  const payload = {
    consent_token: consentToken,
    language_preference: languagePreference || 'auto',
  };
  if (detectedLanguage) {
    payload.detected_language = detectedLanguage;
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/extract`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to extract clinical record');
}

/**
 * Explicit capability boundary flags reflecting actually implemented V2 backend endpoints.
 * Future cutover items (`WP-03C.3.3-C`) are explicitly surfaced rather than bypassed via legacy R1 APIs.
 */
export const V2_CAPABILITY_STATUS = {
  patientRegistry: true,
  consultationCreate: true,
  consultationBundleById: true,
  consultationListAll: false,
  consent: true,
  transcription: true,
  speakerMapping: true,
  extraction: true,
  corrections: false,
  approvalWithServerHash: false,
  synthesis: false,
  communicationPersistence: false,
};
