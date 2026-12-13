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

/**
 * Issue a single-use, expiring patient portal activation token for a patient
 * linked to the active clinic (AUD-001). Never persist or log the raw token.
 */
export async function issuePatientActivationToken({
  clinicId,
  patientId,
  ttlHours = 72,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/patients/${encodeURIComponent(patientId)}/activation-token`,
    {
      method: 'POST',
      body: JSON.stringify({ ttl_hours: ttlHours }),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to issue patient activation token');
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

export async function listConsultations({
  clinicId,
  status,
  patientId,
  limit = 25,
  offset = 0,
  fetchImpl = authenticatedFetch,
}) {
  const params = new URLSearchParams({
    limit: String(limit),
    offset: String(offset),
  });
  if (status) {
    params.set('status', status);
  }
  if (patientId) {
    params.set('patient_id', patientId);
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations?${params.toString()}`,
    { method: 'GET' },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to list clinic consultations');
}

export async function getClinicalContentHash({
  clinicId,
  consultationId,
  versionId,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/clinical-records/${encodeURIComponent(versionId)}/hash`,
    { method: 'GET' },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to fetch canonical clinical content hash');
}

export async function transcribeCorrectionCommand({
  clinicId,
  consultationId,
  audioBlob,
  filename = 'correction.webm',
  language = 'en',
  durationSeconds,
  fetchImpl = authenticatedFetch,
}) {
  const formData = new FormData();
  formData.append('file', audioBlob, filename);
  formData.append('language', language || 'en');
  if (durationSeconds !== undefined && durationSeconds !== null) {
    formData.append('duration_seconds', String(durationSeconds));
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/correction/transcribe`,
    { method: 'POST', body: formData },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to transcribe correction command');
}

export async function interpretCorrectionCommand({
  clinicId,
  consultationId,
  clinicalRecordVersionId,
  commandText,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/correction/interpret`,
    {
      method: 'POST',
      body: JSON.stringify({
        clinical_record_version_id: clinicalRecordVersionId,
        command_text: commandText,
      }),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to interpret correction command');
}

export async function applyCorrectionCommand({
  clinicId,
  consultationId,
  originalRecordVersionId,
  command,
  clinicianConfirmed = false,
  commandReference,
  fetchImpl = authenticatedFetch,
}) {
  if (!clinicianConfirmed) {
    const err = new Error('Explicit clinician confirmation is required before applying a correction.');
    err.status = 400;
    throw err;
  }
  const payload = {
    original_record_version_id: originalRecordVersionId,
    command,
    clinician_confirmed: true,
  };
  if (commandReference) {
    payload.command_reference = commandReference;
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/correction/apply`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to apply clinical correction');
}

export async function approveConsultation({
  clinicId,
  consultationId,
  clinicalRecordVersionId,
  contentHash,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/approve`,
    {
      method: 'POST',
      body: JSON.stringify({
        clinical_record_version_id: clinicalRecordVersionId,
        content_hash: contentHash,
      }),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to approve clinical record');
}

export async function synthesizeConsultation({
  clinicId,
  consultationId,
  clinicalRecordVersionId,
  consentToken,
  text,
  languageCode = 'kn-IN',
  speaker = 'anushka',
  isApproved = false,
  fetchImpl = authenticatedFetch,
}) {
  if (!isApproved) {
    const err = new Error('Doctor approval is required before synthesizing patient audio.');
    err.status = 403;
    throw err;
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/synthesize`,
    {
      method: 'POST',
      body: JSON.stringify({
        clinical_record_version_id: clinicalRecordVersionId,
        consent_token: consentToken,
        text,
        language_code: languageCode,
        speaker,
      }),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to synthesize patient audio');
}

export async function createCommunication({
  clinicId,
  consultationId,
  clinicalRecordVersionId,
  consentToken,
  caregiverConsentToken,
  communicationChannel = 'WHATSAPP',
  languageCode = 'kn',
  recipientType = 'PATIENT',
  recipientContactReference,
  fetchImpl = authenticatedFetch,
}) {
  const payload = {
    clinical_record_version_id: clinicalRecordVersionId,
    consent_token: consentToken,
    communication_channel: communicationChannel,
    language_code: languageCode,
    recipient_type: recipientType,
  };
  if (caregiverConsentToken) {
    payload.caregiver_consent_token = caregiverConsentToken;
  }
  if (recipientContactReference) {
    payload.recipient_contact_reference = recipientContactReference;
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/communications`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to persist communication record');
}

export async function listCommunications({
  clinicId,
  consultationId,
  fetchImpl = authenticatedFetch,
}) {
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/communications`,
    { method: 'GET' },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to list communication records');
}

export async function createReminder({
  clinicId,
  consultationId,
  clinicalRecordVersionId,
  reminderType,
  channel = 'PWA_PUSH',
  title,
  scheduleText,
  scheduledFor,
  timezone = 'Asia/Kolkata',
  idempotencyKey,
  consentToken,
  prescriptionItemId,
  fetchImpl = authenticatedFetch,
}) {
  const payload = {
    clinical_record_version_id: clinicalRecordVersionId,
    reminder_type: reminderType,
    channel,
    title,
    schedule_text: scheduleText,
    timezone,
    idempotency_key: idempotencyKey,
  };
  if (scheduledFor) {
    payload.scheduled_for = scheduledFor;
  }
  if (consentToken) {
    payload.consent_token = consentToken;
  }
  if (prescriptionItemId) {
    payload.prescription_item_id = prescriptionItemId;
  }
  const response = await fetchImpl(
    `${V2_CLINICAL_BASE}/consultations/${encodeURIComponent(consultationId)}/reminders`,
    {
      method: 'POST',
      body: JSON.stringify(payload),
    },
    clinicId
  );
  return parseErrorOrJson(response, 'Failed to create patient reminder');
}

/**
 * Explicit capability boundary flags reflecting actually implemented V2 backend endpoints
 * and wired frontend service helpers.
 * Note: Clinic-side GET /consultations/{id}/reminders is NOT yet implemented on the backend
 * (only POST create and POST cancel exist; patient reads use GET /api/v2/patient/reminders).
 */
export const V2_CAPABILITY_STATUS = {
  patientRegistry: true,
  consultationCreate: true,
  consultationBundleById: true,
  consultationListAll: true,
  consent: true,
  transcription: true,
  speakerMapping: true,
  extraction: true,
  corrections: true,
  approvalWithServerHash: true,
  synthesis: true,
  communicationPersistence: true,
  reminderCreate: true,
  reminderListClinic: false,
};
