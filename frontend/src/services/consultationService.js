const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/$/, '');

function serializeApprovalPayload(patientSummary, prescription, speakerMappings = []) {
  return {
    patient_summary: {
      language: patientSummary?.language || 'kn',
      localized_text: patientSummary?.localizedText || '',
      english_text: patientSummary?.englishText || '',
    },
    prescription: (prescription || []).map((row) => ({
      medicine_name: row.medicine || '',
      dosage: row.dosage || '',
      frequency: row.frequency || '',
      duration: row.duration || '',
      uncertain: Boolean(row.uncertain),
    })),
    speaker_mappings: (speakerMappings || []).map((m) => ({
      speaker_id: m.speaker_id,
      assigned_role: m.assigned_role || 'UNKNOWN',
    })),
  };
}

/**
 * Record explicit patient consent (or decline) bound to consultation ID.
 */
export async function recordConsultationConsent({
  consultationId,
  recordingAccepted,
  caregiverSharingAccepted = false,
  consentVersion = '1.0.0',
}) {
  const response = await fetch(`${API_BASE_URL}/api/consultations/consent`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      consultation_id: consultationId,
      recording_accepted: Boolean(recordingAccepted),
      caregiver_sharing_accepted: Boolean(caregiverSharingAccepted),
      consent_version: consentVersion,
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Consent recording failed (HTTP ${response.status})`);
  }

  return data;
}

function inferAudioExtension(mimeType = '') {
  const normalized = mimeType.toLowerCase();
  if (normalized.includes('wav')) return 'wav';
  if (normalized.includes('ogg')) return 'ogg';
  if (normalized.includes('mp4') || normalized.includes('m4a')) return 'm4a';
  if (normalized.includes('mpeg') || normalized.includes('mp3')) return 'mp3';
  if (normalized.includes('flac')) return 'flac';
  return 'webm';
}

/**
 * Submit consultation audio for sync (<=30s) or batch (>30s..<=600s) diarized transcription.
 */
export async function submitConsultationTranscription({
  audioBlob,
  language,
  durationSeconds,
  consultationId,
  consentToken,
}) {
  const formData = new FormData();
  const extension = inferAudioExtension(audioBlob.type);
  formData.append('file', audioBlob, `consultation.${extension}`);
  formData.append('language', language || 'auto');
  if (typeof durationSeconds === 'number') {
    formData.append('duration_seconds', String(durationSeconds));
  }
  if (consultationId) {
    formData.append('consultation_id', consultationId);
  }
  if (consentToken) {
    formData.append('consent_token', consentToken);
  }

  const response = await fetch(`${API_BASE_URL}/api/consultations/transcribe`, {
    method: 'POST',
    body: formData,
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Transcription submission failed (HTTP ${response.status})`);
  }

  return data;
}

/**
 * Poll transcription job status bound to consultation_id and consent_token.
 */
export async function getConsultationTranscriptionStatus({
  jobId,
  consultationId,
  consentToken,
}) {
  const params = new URLSearchParams({
    consultation_id: consultationId,
    consent_token: consentToken,
  });
  const response = await fetch(
    `${API_BASE_URL}/api/consultations/transcribe/${encodeURIComponent(jobId)}?${params.toString()}`,
    { headers: { Accept: 'application/json' } }
  );

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Failed to fetch job status (HTTP ${response.status})`);
  }

  return data;
}

/**
 * Save clinician-confirmed speaker-role mapping for a consultation.
 */
export async function saveSpeakerRoleMapping({
  consultationId,
  consentToken,
  mappings,
  segments,
  segmentOverrides = [],
}) {
  const response = await fetch(`${API_BASE_URL}/api/consultations/speaker-mapping`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      consultation_id: consultationId,
      consent_token: consentToken,
      mappings: mappings || [],
      segments: segments || [],
      segment_overrides: segmentOverrides || [],
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Speaker role mapping failed (HTTP ${response.status})`);
  }

  return data;
}

/**
 * Run Gemini clinical extraction + deterministic validation on a consented transcript.
 */
export async function extractClinicalNote({
  consultationId,
  consentToken,
  transcript,
  detectedLanguage,
  languagePreference = 'auto',
  roleAttributedSegments = [],
  speakerMappings = [],
}) {
  const response = await fetch(`${API_BASE_URL}/api/consultations/extract`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      consultation_id: consultationId,
      consent_token: consentToken,
      transcript,
      detected_language: detectedLanguage || 'en-IN',
      language_preference: languagePreference || 'auto',
      role_attributed_segments: roleAttributedSegments,
      speaker_mappings: speakerMappings,
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Clinical extraction failed (HTTP ${response.status})`);
  }

  return data;
}

/**
 * Upload <=30s consultation audio to the combined sync FastAPI processing pipeline.
 */
export async function processConsultationAudio({
  audioBlob,
  language,
  durationSeconds,
  consultationId,
  consentToken,
}) {
  const formData = new FormData();
  const extension = (audioBlob.type || '').includes('wav') ? 'wav' : 'webm';
  formData.append('file', audioBlob, `consultation.${extension}`);
  formData.append('language', language || 'auto');
  if (typeof durationSeconds === 'number') {
    formData.append('duration_seconds', String(durationSeconds));
  }
  if (consultationId) {
    formData.append('consultation_id', consultationId);
  }
  if (consentToken) {
    formData.append('consent_token', consentToken);
  }

  const response = await fetch(`${API_BASE_URL}/api/process-consultation`, {
    method: 'POST',
    body: formData,
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Consultation processing failed (HTTP ${response.status})`);
  }

  return data;
}

/**
 * Record explicit server-side approval bound to consultation ID and reviewed content.
 */
export async function approveConsultation({
  consultationId,
  patientSummary,
  prescription,
  speakerMappings = [],
  unassignedClinicalFlags = [],
}) {
  const response = await fetch(`${API_BASE_URL}/api/consultations/approve`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      consultation_id: consultationId,
      doctor_confirmed: true,
      unassigned_clinical_flags: unassignedClinicalFlags,
      ...serializeApprovalPayload(patientSummary, prescription, speakerMappings),
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Consultation approval failed (HTTP ${response.status})`);
  }

  return data;
}

/**
 * Request regional TTS synthesis from Sarvam Bulbul v4 Flash for a server-approved summary.
 */
export async function synthesizePatientAudio({
  consultationId,
  text,
  languageCode,
  speaker = 'auto',
  patientSummary,
  prescription,
  speakerMappings = [],
}) {
  const response = await fetch(`${API_BASE_URL}/api/synthesize`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      consultation_id: consultationId,
      text,
      language_code: languageCode,
      speaker,
      ...serializeApprovalPayload(patientSummary, prescription, speakerMappings),
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Speech synthesis failed (HTTP ${response.status})`);
  }

  return data;
}

/**
 * Transcribe a clinician push-to-talk voice correction command (<=30s).
 */
export async function transcribeVoiceCorrection({
  audioBlob,
  language = 'en',
  durationSeconds,
}) {
  const formData = new FormData();
  const extension = inferAudioExtension(audioBlob.type);
  formData.append('file', audioBlob, `correction.${extension}`);
  formData.append('language', language);
  formData.append('initiator_role', 'DOCTOR');
  if (typeof durationSeconds === 'number') {
    formData.append('duration_seconds', String(durationSeconds));
  }

  const response = await fetch(`${API_BASE_URL}/api/consultations/correction/transcribe`, {
    method: 'POST',
    body: formData,
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(
      data.detail || `Voice command transcription failed (HTTP ${response.status})`
    );
  }
  return data;
}

/**
 * Interpret a clinician correction command into an unapplied PatchCommand preview.
 */
export async function interpretVoiceCorrection({
  consultationId,
  commandText,
  clinicalNote,
}) {
  const response = await fetch(`${API_BASE_URL}/api/consultations/correction/interpret`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      consultation_id: consultationId,
      command_text: commandText,
      initiator_role: 'DOCTOR',
      clinical_note: clinicalNote || {},
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(
      data.detail || `Voice command interpretation failed (HTTP ${response.status})`
    );
  }
  return data;
}

/**
 * Apply a clinician-confirmed PatchCommand, re-validate, and invalidate prior approval.
 */
export async function applyVoiceCorrection({
  consultationId,
  commandId,
  clinicianConfirmed,
  command,
  clinicalNote,
}) {
  const response = await fetch(`${API_BASE_URL}/api/consultations/correction/apply`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify({
      consultation_id: consultationId,
      command_id: commandId,
      clinician_confirmed: Boolean(clinicianConfirmed),
      initiator_role: 'DOCTOR',
      command,
      clinical_note: clinicalNote || {},
    }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.detail || `Voice command apply failed (HTTP ${response.status})`);
  }
  return data;
}
