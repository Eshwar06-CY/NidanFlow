import { getLanguageLabel } from '../data/languages';

/**
 * Build a structured, clinician-approved patient care summary without inventing missing fields.
 */
export function buildStructuredPatientCareSummary(consultation) {
  if (!consultation) return '';

  const summary = consultation.patientSummary || {};
  const note = consultation.clinicalNote || {};
  const rxList = note.prescription || [];

  const lines = [
    `*NidanFlow — Approved Patient Care Summary*`,
    `Consultation: ${consultation.title || 'Clinical Consultation'}`,
    `Language: ${getLanguageLabel(summary.language)}`,
    '',
    '*1. Consultation Explanation*',
    summary.localizedText ? summary.localizedText.trim() : 'Not provided',
  ];

  if (summary.englishText && summary.englishText.trim()) {
    lines.push(`English Reference: ${summary.englishText.trim()}`);
  }

  lines.push('', '*2. Approved Medications*');
  if (rxList.length === 0) {
    lines.push('- No medication prescribed.');
  } else {
    rxList.forEach((item, idx) => {
      const name = (item.medicine || '').trim() || `Medication #${idx + 1}`;
      const details = [
        item.dosage ? `Dosage: ${item.dosage.trim()}` : null,
        item.frequency ? `Timing/Frequency: ${item.frequency.trim()}` : null,
        item.duration ? `Duration: ${item.duration.trim()}` : null,
      ]
        .filter(Boolean)
        .join(' | ');
      lines.push(`- ${name}${details ? ` (${details})` : ''}`);
    });
  }

  lines.push('', '*3. Diet & Lifestyle Advice*');
  lines.push(
    note.lifestyleAdvice?.trim() ||
      summary.lifestyleAdvice?.trim() ||
      'Not separately specified (follow the approved explanation above).'
  );

  lines.push('', '*4. Warning Signs & Precautions*');
  lines.push(
    note.precautions?.trim() ||
      summary.precautions?.trim() ||
      'Not separately specified; seek medical care if symptoms worsen.'
  );

  if (note.followUp?.trim() || summary.followUp?.trim()) {
    lines.push('', '*5. Follow-Up Instructions*');
    lines.push((note.followUp || summary.followUp).trim());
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
