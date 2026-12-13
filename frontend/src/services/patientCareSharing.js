import { getLanguageLabel } from '../data/languages.js';

/**
 * Build a structured, clinician-approved patient care summary without inventing missing fields.
 */
export function buildStructuredPatientCareSummary(consultation) {
  if (!consultation) return '';

  const summary = consultation.patientSummary || {};
  const note = consultation.clinicalNote || {};
  const rxList = note.prescription || [];

  const localized = (summary.localizedText || '').trim();
  const english = (summary.englishText || '').trim();

  const lines = [
    '*NidanFlow — Approved Patient Care Summary*',
    `Consultation: ${consultation.title || 'Clinical Consultation'}`,
    `Language: ${getLanguageLabel(summary.language)}`,
  ];

  if (note.chiefComplaint?.trim()) {
    lines.push(`Complaint: ${note.chiefComplaint.trim()}`);
  }
  if (note.assessment?.trim()) {
    lines.push(`Assessment: ${note.assessment.trim()}`);
  }

  lines.push('', '*1. Consultation Explanation*', localized || 'Clinician input required.');

  if (english && english !== localized) {
    lines.push('', '*English Reference*', english);
  }

  lines.push('', '*2. Approved Medications*');
  if (rxList.length === 0) {
    lines.push(
      consultation.prescriptionIntent === 'NO_MEDICATION_PRESCRIBED' ||
        consultation.noMedicationPrescribed
        ? '- No medication prescribed (explicit clinician decision).'
        : '- No medication prescribed.'
    );
  } else {
    rxList.forEach((item, idx) => {
      const name = (item.medicine || '').trim() || `Medication #${idx + 1}`;
      const details = [
        item.dosage ? `Dosage: ${item.dosage.trim()}` : null,
        item.frequency ? `Frequency: ${item.frequency.trim()}` : null,
        item.duration ? `Duration: ${item.duration.trim()}` : null,
      ]
        .filter(Boolean)
        .join(' | ');
      const sourceLabel =
        item.entrySource === 'CLINICIAN_ENTERED'
          ? 'Clinician-Entered'
          : item.entrySource === 'CLINICIAN_EDITED'
          ? 'Clinician-Edited'
          : item.entrySource === 'AI_EXTRACTED'
          ? 'AI-Extracted'
          : null;
      lines.push(
        `- ${name}${details ? ` — ${details}` : ''}${sourceLabel ? ` [${sourceLabel}]` : ''}`
      );
    });
  }

  const dietAdvice = (
    note.dietLifestyleInstructions ||
    note.lifestyleAdvice ||
    summary.lifestyleAdvice ||
    ''
  ).trim();
  if (dietAdvice) {
    lines.push('', '*3. Diet & Lifestyle Advice*', dietAdvice);
  }

  const precautions = (note.precautions || summary.precautions || '').trim();
  if (precautions) {
    lines.push('', '*4. Precautions*', precautions);
  }

  const followUp = (
    note.followUpInstructions ||
    note.followUp ||
    summary.followUp ||
    ''
  ).trim();
  if (followUp) {
    lines.push('', '*5. Follow-Up Instructions*', followUp);
  }

  return lines.join('\n');
}

/**
 * Convert a base64 audio string into a binary Blob.
 */
export function base64ToAudioBlob(base64Data, contentType = 'audio/wav') {
  const byteChars = atob(base64Data);
  const byteNumbers = new Uint8Array(byteChars.length);
  for (let i = 0; i < byteChars.length; i += 1) {
    byteNumbers[i] = byteChars.charCodeAt(i);
  }
  return new Blob([byteNumbers], { type: contentType });
}

/**
 * Build a shareable File object for the synthesized regional audio.
 */
export function createShareableAudioFile(audioBlob, consultation) {
  const safeId = (consultation?.id || 'consultation').replace(/[^a-zA-Z0-9_-]/g, '-');
  const lang = consultation?.patientSummary?.language || 'kn';
  const ext = (audioBlob.type || '').includes('mpeg') ? 'mp3' : 'wav';
  const filename = `nidanflow-${safeId}-${lang}.${ext}`;
  return new File([audioBlob], filename, { type: audioBlob.type || 'audio/wav' });
}

/**
 * Detect whether the current browser supports Web Share API file sharing.
 */
export function detectFileShareSupport() {
  if (typeof navigator === 'undefined') return false;
  if (typeof navigator.share !== 'function' || typeof navigator.canShare !== 'function') {
    return false;
  }
  try {
    const probeFile = new File([new Uint8Array([0])], 'probe.wav', { type: 'audio/wav' });
    return Boolean(navigator.canShare({ files: [probeFile] }));
  } catch {
    return false;
  }
}

/**
 * Trigger browser download for the synthesized audio Blob.
 */
export function downloadAudioBlob(audioBlob, consultation) {
  const file = createShareableAudioFile(audioBlob, consultation);
  const url = URL.createObjectURL(audioBlob);
  const link = document.createElement('a');
  link.href = url;
  link.download = file.name;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  return file.name;
}
